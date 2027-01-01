#!/bin/zsh -f
# mac-code-guard: avisa si en esta Mac aparece algo del malware que llega en ofertas de trabajo falsas.
#
# Lo corre la lanzadora con --watch, y es el único que tiene Acceso total al disco. Las demás
# opciones son para una persona o su agente, desde la Terminal, casi siempre sin ese permiso.
#
# Las revisiones están en lib/checks.zsh y dejan lo que encuentran en FINDINGS. Aquí se decide cuándo
# corre cada una y qué se hace con eso: lib/events.py lo registra y lib/report.py lo muestra.

export PATH=/usr/bin:/bin:/usr/sbin:/sbin
umask 077
unset EPOCHREALTIME EPOCHSECONDS epochtime  # si la Terminal trae una así, zsh no pone su reloj
zmodload zsh/datetime zsh/zselect zsh/stat

HERE=${0:A:h}
for part in common indicators checks; do
  source "$HERE/lib/$part.zsh" 2>/dev/null && continue
  print -ru2 -- 'A mac-code-guard le falta una parte. Vuelve a instalarlo.'
  exit 5
done

HELP='Uso: mac-code-guard [opción]

  --check                  Revisa todo ahora y muestra lo que encuentra. No guarda nada. Es lo que hace sin opción.
                           Sale con 0 si no hay alertas, 1 si hay alguna y 5 si algo no se pudo revisar.
  --fix                    Lo mismo, y vuelve a poner en marcha el centro de notificaciones si está congelado.
  --request check          Le pide a la vigilancia una revisión completa ahora.
  --request baseline       Le pide que tome como conocido lo que hay hoy en la Mac.
  --pending                Lo que está sin revisar, en JSON, con el «key» y el «digest» de cada cosa.
  --accept KEY [DIGEST]    Acepta un aviso. Con DIGEST, solo si no cambió desde que lo viste.
  --ack                    Marca como revisados todos los cambios.
  --finish-install         Termina la instalación si no queda nada pendiente. Sale con 0 si terminó, 3 si hay una
                           alerta, 4 si falta aceptar un aviso y 5 si no se pudo comprobar.
  --test-alert             Crea una alerta de prueba, que se quita sola con la siguiente revisión completa.
  --show-icon              Vuelve a mostrar el ícono de la barra de menú.
  --list [--json]          Lo que se bloquea y se vigila: lo del repositorio y lo tuyo. Sale con 5 si lo tuyo no se
                           puede leer.
  --add-domain DOMINIO     Bloquea un sitio en esta Mac y avisa si aparece. --remove-domain lo quita.
  --add-file RUTA          Vigila otro archivo de inicio de tu carpeta personal. --remove-file lo quita.
                           Estas cuatro dicen qué va a cambiar, lo confirmas y macOS te pide la contraseña. Salen
                           con 1 si no se cambió nada.
  --update-wait DÍAS       Pone en los archivos de npm, pnpm, bun y yarn la espera que elegiste en «Ajustes». DÍAS es
                           la de antes. Sale con 1 si te toca hacer algo, y dice qué.
  --analyze-repo URL [--install] [--review-package-code]
                  [--summary|--quiet|--verbose|--full|--json]
                  [--severity critical|high|medium|low] [--no-color] [--no-icons]
                           Analiza un repositorio antes de clonarlo, en una máquina desechable, y muestra el
                           informe. Con --install, además instala sus dependencias dentro de la máquina. Con
                           --review-package-code, revisa también el código de todos los paquetes buscando
                           dominios; tarda varios minutos más. Sale con 0 si no encontró nada sospechoso, 1 si
                           hay que revisar, 2 si no hay que clonarlo, 3 si algo no se pudo hacer y 130 si se
                           canceló.
  clone-guard enable|disable|status
                           Enciende, apaga o muestra la pregunta antes de clonar un dueño desconocido. Sale con
                           3 si no se pudo guardar.
  npm-guard ACCIÓN…        La protección de npm, pnpm, bun y yarn. Sus órdenes son revisar, confiar, proyectos,
                           olvidar, permitir, quitar, enable, disable y estado (status). `mcg npm-guard ayuda` da los detalles.
  --version, --help

Sale con 2 si la opción no existe y con 3 si algo no se pudo guardar.
La vigilancia corre sola con --watch: no la abras a mano.'

# Tiempos, en segundos.
QUICK_EVERY=10    # secciones 1, 2 y 4
FULL_EVERY=300    # todas
REST=5            # lo que espera un pedido después de una revisión completa
ANSWER_LIMIT=60   # lo que --finish-install espera a la vigilancia
TICK=100          # lo que dura un segundo, en centésimas
ROUNDS=0          # vueltas de --watch; con 0 nunca termina

# --- Programas de lib/ ---

# Sus errores no se muestran, porque son para quien programa: quien los llama dice qué pasó.
events() { "$PYTHON" -I -B "$LIB/events.py" "$DATA" "$@" 2>/dev/null; }
store() { "$PYTHON" -I -B "$LIB/store.py" "$DATA" "$@" 2>/dev/null; }
print_findings() { print -rn -- "${(j::)FINDINGS}"; }

# --- Revisiones ---

# save_findings OPCIÓN…: compara lo encontrado con lo anterior y lo registra. Falla si no pudo con todo.
save_findings() {
  local browser_watch=off
  browser_checks_on && browser_watch=on
  full_disk_access
  print_findings | events reconcile "$@" --blocked "${(j:,:)BLOCKED}" --fda $REPLY --browser-watch $browser_watch || return
  (( ! SHELL_FILES_READY )) || save_shell_files
}

# save_browser_baseline: la primera vez que la vigilancia de los navegadores está encendida con su permiso, agrega a la
# línea base lo que ya había en los navegadores: sin eso, al encenderla todo lo existente parecería nuevo. La toma una
# sola vez y no toca el resto de la línea base. Si todavía no hay línea base, la guarda la instalación o el pedido.
save_browser_baseline() {
  local text
  local -a known
  browser_checks_on || return 0
  text=$("$PYTHON" -I -B "$LIB/store.py" "$DATA" read baseline.txt 2>/dev/null) || return 0
  known=(${(f)text})
  (( ! ${known[(Ie)$BASELINE_MARK]} )) || return 0
  browser_baseline || return 0
  { print -rn -- "$text"; [[ -z $text || $text == *$'\n' ]] || print; print -rl -- $reply } |
    store write baseline.txt || true  # si no se puede, se vuelve a probar en la próxima revisión completa
  return 0
}

check_and_save_quick() {
  FINDINGS=() BLOCKED=()
  quick_checks
  save_findings --sections 1,2,4
}

check_and_save_all() {
  local sections=1,2,3,4,5,6,7,8,9,10,11,12,13
  FINDINGS=() BLOCKED=()
  save_browser_baseline
  full_checks
  browser_checks_on || sections=1,2,3,4,8,9,10,11,13
  save_findings --sections $sections --full
}

# --- Vigilancia ---

wait_a_second() { zselect -t $TICK; }  # sin abrir un programa cada vez, como haría sleep

typeset -A SERVED=()  # los pedidos ya atendidos que no se pudieron borrar

# take_request NOMBRE: si alguien dejó ese pedido, lo borra. Uno que no se puede borrar vale una sola
# vez: si no, la vigilancia haría una revisión completa tras otra.
take_request() {
  local file="$DATA/request-$1"
  if [[ ! -e $file && ! -L $file ]]; then
    SERVED[$1]=
    return 1
  fi
  [[ -z $SERVED[$1] ]] || return 1
  store remove "request-$1" || SERVED[$1]=yes
}

# Da vueltas para siempre. Cada una hace lo que diga `next`: check, baseline o, si está vacío, lo rápido.
watch() {
  local next=check request
  integer until_full=FULL_EVERY rest second round
  for (( round = 1; ; round++ )); do
    choose_python  # el de antes puede desaparecer con una actualización, y esto sigue corriendo
    browser_watch_on
    case $next in
      check) survive check_and_save_all ;;
      baseline) save_baseline ;;
      *) survive check_and_save_quick ;;
    esac
    (( round != ROUNDS )) || return 0

    # Pedir una revisión tras otra no puede ocupar la Mac todo el tiempo.
    rest=1
    [[ -z $next ]] || rest=REST until_full=FULL_EVERY
    next=
    for (( second = 1; second <= QUICK_EVERY || second <= rest; second++ )); do
      wait_a_second
      (( until_full-- ))
      (( second >= rest )) || continue
      for request in baseline check; do
        ! take_request $request || { next=$request; break 2 }
      done
    done
    [[ -n $next ]] || (( until_full > 0 )) || next=check
  done
}

# Lo que hay hoy pasa a ser lo conocido. Solo la vigilancia puede hacerlo: es la que ve los navegadores.
# Primero revisa todo, y solo la guarda si no hay nada que resolver. No marca nada como revisado.
save_baseline() {
  local problem= lines result verdict=unknown
  ! survive check_and_save_all || verdict=$(events verdict 0)
  case $verdict in
    clean)
      if ! lines=$(system_baseline); then
        problem='algo de lo que se guarda en ella no se pudo leer'
      else
        result=0
        print -r -- "$lines" | store write baseline.txt || result=$?
        case $result in
          0) events baseline-saved ;;  # si falla, la línea base vale igual: solo cambia lo que dice el registro
          4) problem='es demasiado grande, o en su lugar hay algo que no es un archivo normal' ;;
          *) problem='no se pudo escribir' ;;
        esac
      fi ;;
    alert) problem='hay una alerta sin resolver' ;;
    warning) problem='falta aceptar un aviso' ;;
    incomplete) problem='algo no se pudo revisar' ;;
    *) problem='no se pudo guardar o leer el resultado de la revisión' ;;
  esac
  [[ -z $problem ]] || events add info 'No se guardó la línea base' "No se guardó porque $problem." \
    'Resuelve lo que está pendiente y vuelve a pedirla.'
}

# --- Terminar la instalación ---

# Cambia cada vez que se guarda: store.py escribe un archivo nuevo y lo pone en su lugar.
baseline_id() {
  local -A info
  zstat -L -H info -- "$DATA/baseline.txt" 2>/dev/null && print -r -- "$info[inode] $info[mtime]"
}

# stop_install MOTIVO: dice en una línea qué hacer y sale con el código que le toca. MOTIVO puede ser
# una respuesta de `events verdict`.
stop_install() {
  case $1 in
    alert)
      print -r -- "Hay una alerta: no sigas instalando. Mírala con «mac-code-guard --pending» o, si ahí no sale, en el registro, y haz lo que dice. Marcarla como revisada solo alcanza si su «Qué hacer» empieza con «$IF_YOU_DID_IT» o «$IF_YOU_PUT_IT», o si dice «Ya no se ve», y solo la marca la persona, en el registro."
      return 3 ;;
    warning)
      # «Ver qué falta…» solo sale la primera vez, sin la línea base.
      [[ -z $(baseline_id) ]] || {
        print -r -- 'Falta confirmar avisos: haz clic en el candado de la barra de menú, elige «Abrir mac-code-guard…» y, en «Registro», marca como revisados los que reconozcas. O míralos con «mac-code-guard --pending», acepta uno por uno con «mac-code-guard --accept KEY DIGEST» los que reconozcas y vuelve a correr esto.'
        return 4
      }
      print -r -- 'Falta confirmar avisos: haz clic en el candado de la barra de menú y elige «Ver qué falta…», que también deja terminar ahí. O míralos con «mac-code-guard --pending», acepta uno por uno con «mac-code-guard --accept KEY DIGEST» los que reconozcas y vuelve a correr esto.'
      return 4 ;;
    incomplete) print -r -- 'No se pudo comprobar: algo no se pudo revisar. El registro dice qué y por qué. Después, vuelve a correr esto.' ;;
    folder) print -r -- 'No se pudo comprobar: no se puede escribir en la carpeta de datos.' ;;
    baseline) print -r -- 'No se pudo comprobar: la vigilancia no guardó la línea base. El registro dice por qué; resuélvelo y vuelve a correr esto.' ;;
    *) print -r -- 'No se pudo comprobar: la vigilancia no terminó una revisión. Mira que MacCodeGuard esté abierta y vuelve a correr esto.' ;;
  esac
  return 5
}

finish_install() {
  local verdict= old_baseline=$(baseline_id)
  integer since=EPOCHSECONDS
  float deadline
  zselect -t 100  # la hora de cada revisión no guarda fracciones: así la que se pide es de otro segundo
  store write request-check < /dev/null || { stop_install folder; return }
  deadline=$(( EPOCHREALTIME + ANSWER_LIMIT ))
  while [[ $verdict == (|waiting) ]] && (( EPOCHREALTIME < deadline )); do
    wait_a_second
    verdict=$(events verdict $since)
  done
  [[ $verdict == clean ]] || { stop_install $verdict; return }

  store write request-baseline < /dev/null || { stop_install folder; return }
  deadline=$(( EPOCHREALTIME + ANSWER_LIMIT ))
  while (( EPOCHREALTIME < deadline )); do
    wait_a_second
    verdict=$(events verdict $since)  # va antes de mirar la línea base: algo pudo aparecer mientras tanto
    [[ $verdict != (alert|warning|incomplete) ]] || { stop_install $verdict; return }
    if [[ $verdict == clean && $(baseline_id) != $old_baseline ]]; then
      print -r -- 'Listo: se guardó la línea base y la vigilancia está activa. No tienes que hacer nada más.'
      return 0
    fi
  done
  stop_install baseline
}

# --- Las demás opciones ---

check_by_hand() {
  local text result=0
  browser_watch_on
  full_checks --no-save
  text=$(print_findings | "$PYTHON" -I -B "$LIB/report.py" "${(j:,:)BLOCKED}" --browser-watch "$BROWSER_WATCH" 2>/dev/null) || result=$?
  if [[ -z $text ]]; then  # Python también sale con 1 cuando se cae
    print -ru2 -- 'La revisión quedó incompleta: no se pudo mostrar el resultado. Vuelve a instalar mac-code-guard.'
    return 5
  fi
  print -r -- "$text"
  return result
}

fix() {
  local result=0
  check_by_hand || result=$?
  if (( $#FROZEN_PIDS )); then
    if kill -CONT $FROZEN_PIDS 2>/dev/null; then
      print -r -- 'El centro de notificaciones volvió a funcionar.'
    else
      print -ru2 -- 'No se pudo poner en marcha el centro de notificaciones. Reinicia la Mac.'
    fi
  fi
  return result
}

# say MENSAJE ORDEN…: el mensaje, si la orden termina bien.
say() {
  local message=$1
  shift
  if "$@"; then
    print -r -- "$message"
  else
    print -ru2 -- 'No se pudo hacer: hay un problema con los archivos de mac-code-guard. Mira el registro o vuelve a instalarlo.'
    return 3
  fi
}

test_alert() {
  FINDINGS=()
  finding alerta 0 test prueba 'Esta es una alerta de prueba' 'No pasa nada: así se ve una alerta de mac-code-guard.' \
    'No tienes que hacer nada. Se quita sola con la siguiente revisión completa, en 5 minutos o menos.'
  print_findings | events reconcile --sections 0
}

accept() {
  local result=0
  events accept "$@" || result=$?
  case $result in
    0) print -r -- 'Aceptado: no vuelve a avisar mientras no cambie.' ;;
    1) print -ru2 -- 'No se aceptó nada: ya no está o cambió desde que lo viste. Míralo otra vez con «mac-code-guard --pending».' ;;
    *) print -ru2 -- 'No se pudo aceptar. Solo se aceptan avisos, nunca una alerta ni la falta de un permiso. Mira qué queda con «mac-code-guard --pending».' ;;
  esac
  return result
}

list() {
  local text result=0
  text=$("$PYTHON" -I -B "$LIB/report.py" --list "$@" 2>/dev/null) || result=$?
  if [[ -z $text ]]; then
    print -ru2 -- 'No se pudo mostrar la lista. Vuelve a instalar mac-code-guard.'
    return 3
  fi
  print -r -- "$text"
  return result
}

# analyze_repo URL [--install]: analiza un repositorio antes de clonarlo. Lo hace repos/analyze.py,
# como la persona y desde la carpeta protegida: nunca en la lanzadora ni con permisos. La dirección
# nunca se evalúa aquí: va como argumento a Python, que la valida y la rechaza si no sirve.
analyze_repo() {
  local program="$HERE/repos/analyze.py"
  if [[ ! -f $program ]]; then
    print -ru2 -- 'El análisis de repositorios no está en esta instalación. Vuelve a instalar mac-code-guard.'
    return 3
  fi
  local -a args=("$@")
  if (( $# == 0 )) || [[ ${args[1]-} == -* ]]; then
    wrong_usage
    return 2
  fi
  local -i i=2
  local flag
  while (( i <= $# )); do
    flag=${args[i]}
    case $flag in
      --install|--review-package-code|--summary|--quiet|--verbose|--full|--json|--no-color|--no-icons) ;;
      --severity)
        (( i += 1 ))
        [[ ${args[i]-} == (critical|high|medium|low) ]] || { wrong_usage; return 2; }
        ;;
      *) wrong_usage; return 2 ;;
    esac
    (( i += 1 ))
  done
  MACGUARD_SAVE_REPORT=1 "$PYTHON" -I -B "$program" "$@"
}

# clone_guard_setting ACCIÓN: enciende, apaga o muestra la pregunta antes de clonar. La decisión se guarda en los datos
# de la persona, y clone-guard.zsh la lee en el siguiente git clone.
clone_guard_setting() {
  local program="$HERE/repos/clone_guard.py" action=$1 said= result=0
  if [[ ! -r $program ]]; then
    print -ru2 -- 'La pregunta antes de clonar no está en esta instalación. Vuelve a instalar mac-code-guard.'
    return 3
  fi
  case $action in
    enable)
      "$PYTHON" -I -B "$program" enable >/dev/null 2>&1 || result=$?
      (( result )) || print -r -- 'La pregunta antes de clonar quedó encendida.' ;;
    disable)
      "$PYTHON" -I -B "$program" disable >/dev/null 2>&1 || result=$?
      (( result )) || print -r -- 'La pregunta antes de clonar quedó apagada.' ;;
    status)
      said=$("$PYTHON" -I -B "$program" status 2>/dev/null) || result=$?
      if (( ! result )); then
        if [[ $said == *'"enabled": true'* ]]; then
          print -r -- 'La pregunta antes de clonar está encendida.'
        else
          print -r -- 'La pregunta antes de clonar está apagada.'
        fi
      fi ;;
    *) wrong_usage; return 2 ;;
  esac
  if (( result )); then
    print -ru2 -- 'No se pudo leer ni cambiar la pregunta antes de clonar. Vuelve a instalar mac-code-guard.'
    return 3
  fi
}

# change_list add|remove domain|file VALOR: la persona confirma y own-list.zsh lo hace como root, después de
# comprobar todo otra vez.
change_list() {
  local program="$ROOT_DIR/own-list.zsh" sudo=/usr/bin/sudo value answer= result=0
  [[ -z $SYS ]] || sudo="$MACGUARD_TEST_ROOT/bin/sudo"  # una prueba no puede llegar al de verdad
  value=$("$PYTHON" -I -B "$LIB/own_list.py" "$OWN_LIST" "$SYS/etc/hosts" check $1 $2 "$3" "$HOME" 2>/dev/null) || result=$?
  if (( result )); then
    print -ru2 -- "${value:-No se pudo comprobar. Vuelve a instalar mac-code-guard.}"
    (( result == 1 )) && [[ -n $value ]] && return 1
    return 3
  fi
  if [[ ! -f $program ]]; then
    print -ru2 -- 'No se cambió nada: mac-code-guard no está instalado en esta Mac.'
    return 3
  fi

  local what="$1 $2"
  local -a ours=(${=C2_DOMAINS} '~/'${^${=STARTUP_FILES}})
  [[ $1 == remove ]] && (( $ours[(Ie)$value] )) && what=repeated  # una versión nueva trajo algo que ya era propio
  case $what in
    'add domain') print -r -- "Tu Mac dejará de abrir $value. No incluye sus subdominios." ;;
    'remove domain') print -r -- "Tu Mac podrá abrir otra vez $value." ;;
    'add file') print -r -- "mac-code-guard te avisará de cada cambio en $value." ;;
    'remove file') print -r -- "mac-code-guard dejará de vigilar $value." ;;
    repeated) print -r -- "$value sale de tu lista, pero sigue en la del repositorio." ;;
  esac
  print -rn -- 'Si sigues, macOS te pide la contraseña de tu Mac. ¿Seguir? [s/N] '
  read -r answer || print
  if [[ $answer != [sS](|[iI]|í|Í) ]]; then
    print -r -- 'No se cambió nada.'
    return 1
  fi
  # Con -k siempre pide la contraseña y no la recuerda: si no, otro programa de esta Terminal podría usarla.
  $sudo -k /bin/zsh -f "$program" $1 $2 "$value" || result=$?
  case $result in
    0) print -r -- 'Listo. Puedes verlo con «mac-code-guard --list».' ;;
    1|3) return result ;;  # el motivo ya lo dijo el programa, o sudo
    *) print -ru2 -- 'No se pudo cambiar la lista.'; return 3 ;;
  esac
}

# update_wait DÍAS: el número que eligió la persona ya está en la carpeta protegida, donde lo dejó wait-days.zsh como
# administrador. Falta llevarlo a sus archivos. DÍAS es lo que esperaban antes.
update_wait() {
  local folder=$HERE days said result=0
  if ! read_wait; then
    print -r -- "No se pudieron leer los días de espera que elegiste${REPLY:+: $REPLY}." \
      'Elígelos otra vez en «Ajustes». Si sigue igual, vuelve a instalar mac-code-guard.'
    return 1
  fi
  days=$REPLY
  [[ -d $folder/install ]] || folder=$HERE/..  # en el repositorio
  said=$("$PYTHON" -I -B "$folder/install/user_config.py" wait --home "$HOME" --days $days --was "$1" 2>/dev/null) ||
    result=$?
  (( result != 2 )) || { wrong_usage; return }
  if [[ -z $said ]]; then
    said="No hubo que cambiar los archivos de npm, pnpm, bun y yarn: ya esperaban $(days_text $days) o más."
    (( ! result )) ||
      said='No se pudo cambiar la espera en los archivos de npm, pnpm, bun y yarn. Vuelve a instalar mac-code-guard.'
  fi
  print -r -- "$said"
  if [[ $days != $1 ]] && ! events add info "La espera pasó de $1 a $(days_text $days)" "$said" ''; then
    print -r -- 'El cambio no quedó en el registro: hay un problema con los archivos de mac-code-guard. Vuelve a instalarlo.'
    result=1
  fi
  store write request-check < /dev/null  # los avisos de la espera cambian con el número
  return $(( result > 0 ))
}

pending() {
  events pending && return
  print -ru2 -- 'No se pudo leer todo lo que está sin revisar: puede faltar algo en la lista.'
  return 3
}

# version: la instalada y, si se sabe, de qué commit salió. COMMIT lo escribe build.zsh. Si no tiene su forma exacta, no se
# sabe, y nada de lo que diga se muestra.
version() {
  setopt local_options extended_glob
  local folder commit=
  for folder in "$HERE" "$HERE/.."; do  # instalado, o en el repositorio
    [[ -r $folder/VERSION ]] || continue
    if read_start "$folder/COMMIT" 64 && [[ $REPLY == [0-9a-f](#c40)(|-dirty)$'\n' ]]; then
      commit=" ($REPLY[1,7]"
      [[ $REPLY != *-dirty* ]] || commit+=', con cambios'
      commit+=')'
    fi
    print -r -- "$(<"$folder/VERSION")$commit"
    return
  done
  print -ru2 -- 'No se sabe qué versión es. Vuelve a instalar mac-code-guard.'
  return 3
}

wrong_usage() {
  print -ru2 -- 'Esa opción no existe o le falta algo. Míralas todas con «mac-code-guard --help».'
  return 2
}

[[ -z $SYS || ! -r $MACGUARD_TEST_ROOT/overrides.zsh ]] || source "$MACGUARD_TEST_ROOT/overrides.zsh"  # solo en las pruebas

(( $# )) || set -- --check
case "$1 $#" in
  '--watch 1') watch ;;
  '--check 1') check_by_hand ;;
  '--fix 1') fix ;;
  '--request 2')
    [[ $2 == (check|baseline) ]] || { wrong_usage; exit }
    say 'Pedido. La vigilancia lo atiende en unos segundos, si MacCodeGuard está abierta.' store write "request-$2" < /dev/null ;;
  '--pending 1') pending ;;
  '--accept '[23]) accept "${@[2,-1]}" ;;
  '--ack 1') say 'Los cambios quedaron marcados como revisados.' events ack ;;
  '--finish-install 1') finish_install ;;
  '--test-alert 1') say 'Alerta de prueba creada. Se quita sola en 5 minutos o menos.' test_alert ;;
  '--show-icon 1') say 'El ícono vuelve a aparecer en unos segundos.' store write request-show-icon < /dev/null ;;
  '--list 1') list ;;
  '--list 2')
    [[ $2 == --json ]] || { wrong_usage; exit }
    list --json ;;
  '--analyze-repo '*)
    analyze_repo "${@[2,-1]}" ;;
  '--add-domain 2') change_list add domain "$2" ;;
  '--remove-domain 2') change_list remove domain "$2" ;;
  '--add-file 2') change_list add file "$2" ;;
  '--remove-file 2') change_list remove file "$2" ;;
  '--update-wait 2') update_wait "$2" ;;
  'clone-guard 2') clone_guard_setting "$2" ;;
  '--version 1') version ;;
  '--help 1') print -r -- "$HELP" ;;
  *) wrong_usage ;;
esac
