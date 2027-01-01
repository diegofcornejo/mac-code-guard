# Lo que comparten las partes que corren como la persona: install.zsh, check-prereqs.zsh, start.zsh, verify.zsh,
# update.command y uninstall.zsh.
# El paso de administrador no carga nada de aquí.

setopt extended_glob
INSTALL=${${(%):-%x}:A:h}

# quit CÓDIGO TEXTO
quit() {
  print -ru2 -- "$2"
  exit $1
}

(( EUID )) || quit 1 'Corre esto sin sudo, con tu usuario: lo que cambia es de tu carpeta personal.'
[[ ${HOME-} == /* && -d $HOME ]] || quit 1 'No se sabe cuál es tu carpeta personal: falta HOME.'

unset EPOCHREALTIME EPOCHSECONDS  # si la Terminal trae una así, zsh no pone su reloj
zmodload zsh/datetime zsh/zselect
CODE=${INSTALL:h}  # donde está lib/: instalado, una carpeta arriba. En el repositorio, en src/
[[ -d $CODE/lib ]] || CODE+=/src
source "$CODE/lib/common.zsh" 2>/dev/null ||
  quit 1 'A mac-code-guard le falta una parte. Trae otra vez el repositorio con git y vuelve a correr esto.'

ID=dev.maccodeguard
AGENTS=(launcher bar update)
typeset -A NAMES=(launcher 'la vigilancia' bar 'el ícono' update 'la búsqueda de versiones nuevas')
# El programa de cada uno.
typeset -A RUNS=(
  launcher "$ROOT_DIR/MacCodeGuard.app/Contents/MacOS/MacCodeGuard"
  bar "$ROOT_DIR/MacCodeGuardBar.app/Contents/MacOS/MacCodeGuardBar"
  update /bin/zsh
)
PLISTS=$SYS/Library/LaunchAgents
CACHE=$HOME/Library/Caches/mac-code-guard-build  # la de build.zsh

# Tiempos, en segundos.
STOP_LIMIT=20    # lo que puede tardar un agente en terminar
ANSWER_LIMIT=60  # lo que start.zsh espera a la vigilancia
ANSWER_AGE=660   # con una respuesta más vieja, la vigilancia no está contestando: lo mismo que usa el ícono
LOAD_TRIES=5     # veces que se intenta cargar un agente: launchd puede tardar en aceptarlo otra vez

# --- Lo que cambia la sesión de la persona ---

# En una prueba solo hay programas simulados. Si falta uno, falla: nunca llega al de verdad.
PROGRAMS=(/bin/launchctl /usr/bin/defaults /usr/bin/sudo)
[[ -z $SYS ]] || PROGRAMS=("$MACGUARD_TEST_ROOT/bin/"${^PROGRAMS:t})
launchctl() { "$PROGRAMS[1]" "$@"; }
defaults() { "$PROGRAMS[2]" "$@"; }
sudo() { "$PROGRAMS[3]" "$@"; }

# pause SEGUNDOS: también con fracciones. zselect cuenta en centésimas enteras, y con «50.» no espera nada.
pause() {
  integer hundredths=$(( $1 * 100 ))
  zselect -t $hundredths
}

# --- Decir cómo está cada cosa ---

# La vigilancia contesta y no tiene el permiso de Acceso total al disco, o no lo sabe: no es que no conteste. Ese permiso
# solo hace falta para vigilar tu navegador, y el paso a paso para darlo está en Recomendaciones. Lo dicen start.zsh y
# verify.zsh.
NO_PERMISSION_OFF="la vigilancia contesta. El permiso de Acceso total al disco no hace falta para el resto de mac-code-guard: solo para vigilar tu navegador, que está apagado. Si lo quieres, enciéndelo en Recomendaciones, en la ventana que abre el ícono, que muestra el paso a paso para darlo."
NO_PERMISSION_ON="la vigilancia contesta, pero no tiene el permiso de Acceso total al disco, que hace falta para vigilar tu navegador. En Recomendaciones, en la ventana que abre el ícono, está el paso a paso para darlo."
UNKNOWN_PERMISSION="la vigilancia contesta, pero no pudo saber si tiene el permiso de Acceso total al disco, que solo hace falta para vigilar tu navegador. En Recomendaciones, en la ventana que abre el ícono, está el paso a paso para darlo. Si ya estaba dado, $FAILURE"

# Sin la línea base, el ícono está naranja y nadie nota lo que cambie.
NOT_FINISHED='falta terminar la instalación. Haz clic en el candado de la barra de menú y elige «Ver qué falta…»: ahí confirmas los avisos, si hay, y pulsas «Terminar la instalación». En la Terminal es: mac-code-guard --finish-install'
is_finished() { [[ -e $DATA/baseline.txt ]]; }

RESULT=0
good() { print -r -- "Bien: $1"; }
bad() {
  print -r -- "Mal: $1"
  RESULT=1
}
note() { print -r -- "Nota: $1"; }

# other_shell: la Terminal de la persona no usa zsh. Deja en REPLY qué significa eso.
other_shell() {
  local shell=${${SHELL-}:t}
  [[ $shell != zsh ]] || return 1
  REPLY="tu Terminal usa ${${shell//[^a-zA-Z0-9._-]/?}:-otro programa}: npm-guard y la orden mac-code-guard solo cargan en zsh. Lo demás sí funciona."
}

is_admin() { [[ " $(id -Gn 2>/dev/null) " == *' admin '* ]]; }

is_yes() { [[ $1 == [sS](|[iI]|í|Í) ]]; }  # lo que contestó la persona

# --- Instalar y actualizar ---

# De dónde se publica, como lo muestra check-prereqs.zsh: sin usuario. Aquí, también sin «.git».
ADDRESSES=({https://github.com/,github.com:,ssh://github.com/}diegofcornejo/mac-code-guard)

done_with() { print -r -- "✓ $1"; }

# no_alerts: no hay una alerta sin revisar. Si la hay, o si no se puede saber, lo dice y falla: no es momento de poner la
# contraseña.
no_alerts() {
  local alerts
  if ! alerts=$(state waiting); then
    print -ru2 -- 'No se pudo leer si hay una alerta. Haz clic en el candado de la barra de menú y mira qué dice «Estado».'
    return 1
  fi
  [[ -n $alerts ]] || return 0
  print -ru2 -- "Hay una alerta sin resolver:"$'\n'"${(F)${(f)alerts}/#/  - }"
  print -ru2 -- 'Atiéndela antes, en «Registro», en la ventana que abre el candado. Hasta entonces no pongas tu contraseña.'
  return 1
}

# is_watching: la vigilancia contestó hace poco, así que esta Mac ya se está revisando. Una hora del futuro no demuestra nada.
is_watching() {
  local -a said=(${=$(state watch)})
  (( ${said[1]:-0} > EPOCHSECONDS - ANSWER_AGE && ${said[1]:-0} <= EPOCHSECONDS ))
}

# Lo que se dice con una alerta, antes o después de instalar.
ALERT_HELP="Hay una alerta: $ALERT_STEPS
Los pasos completos están en «Qué hacer ante una alerta»: $ADDRESSES[1]#qué-hacer-ante-una-alerta"

# no_malware PROGRAMA: lo busca con ese mac-code-guard.zsh, antes de la contraseña y cuando nadie está vigilando la Mac. Sale
# con 3 si hay una alerta y con 1 si no se pudo revisar, y dice por qué.
no_malware() {
  local said
  integer code=0
  print -r -- 'Buscando rastros de malware conocido…'
  said=$(/bin/zsh -f "$1" --check 2>&1 < /dev/null) || code=$?
  if (( code == 1 )); then
    print -r -- "$said"$'\n\n'"$ALERT_HELP"
    return 3
  elif [[ $code != (0|5) || ( $code == 5 && ${said##*$'\n'} != Resultado:* ) ]]; then
    print -r -- "$said"
    return 1
  fi
  done_with "No hay alertas. ${said##*$'\n'}"
  [[ ${said##*$'\n'} != Resultado:* ]] ||
    print -r -- '  Es normal: los avisos los verás al final, en la ventana, y desde la Terminal no se puede revisar todo.'
}

# as_admin: el paso de administrador, con lo que dejó build.zsh. Sale con el código de install-root.zsh, que ya dijo por qué si
# no terminó. La contraseña la recibe sudo: nunca pasa por aquí.
# Deja CHANGED en 1 si cambió algo, y STOPPED en 1 si la persona apretó Ctrl+C. Una cosa no quita la otra: si install-root.zsh ya
# empezó a cambiar algo, no le hace caso y termina. Por eso lo que dice va a un archivo: dentro de $(…), Ctrl+C se llevaría su
# código, y aquí se diría que no se instaló nada.
CHANGED=0 STOPPED=0
as_admin() {
  setopt local_options local_traps
  local stage=$CACHE/stage before=$(installed_folder) file said line writer reader
  local program=$stage/install/install-root.zsh
  integer code=0
  file=$(mktemp "$CACHE/said.XXXXXX") && exec {writer}> "$file" {reader}< "$file" && /bin/rm -f -- "$file" || {
    print -ru2 -- "No se pudo escribir en «$CACHE»."
    return 1
  }
  print -r -- "
Falta el paso de administrador. Pon tu contraseña, o tu huella si la activaste para sudo. Si pasan 5 minutos sin ponerla,
aprieta Ctrl+C y empieza otra vez. Es esta orden:

  sudo -k /bin/zsh -f ${(qq)program} ${(qq)stage}
"
  trap 'STOPPED=1' INT
  sudo -k /bin/zsh -f "$program" "$stage" >&$writer || code=$?
  exec {writer}>&-
  said=$(<&$reader)
  exec {reader}<&-
  [[ $code != (0|3) && $(installed_folder) == "$before" ]] || CHANGED=1
  # Solo lo que no dice siempre. Lo del permiso lo sabe mejor la vigilancia, cuando arranca.
  for line in "${(@f)said}"; do
    [[ -z $line || $line == (Quedó instalada|Los dominios de la lista,|La app lanzadora|LAUNCHER=)* ]] || print -r -- "$line"
  done
  return code
}
# install-root.zsh pone una carpeta nueva en el lugar de la que había.
installed_folder() { /usr/bin/stat -f %i "$ROOT_DIR" 2>/dev/null; }

# --- Los agentes ---

# agent NOMBRE: lo que launchd sabe de ese agente, en AGENT. Falla si no está cargado.
# Solo lee las líneas de primer nivel: más adentro van las variables del programa.
typeset -A AGENT
agent() {
  local line said key
  AGENT=()
  said=$(launchctl print "gui/$UID/$ID.$1" 2>/dev/null) || return
  for line in "${(@f)said}"; do
    [[ $line == $'\t'[^$'\t']*' = '* ]] || continue
    key=${${line#$'\t'}%% = *}
    (( ${+AGENT[$key]} )) || AGENT[$key]=${line#* = }
  done
}

# turned_off NOMBRE: la persona lo apagó en Ajustes. Puede seguir andando hasta que cierre su sesión.
turned_off() {
  [[ $(launchctl print-disabled "gui/$UID" 2>/dev/null) == *"\"$ID.$1\" => "(disabled|true)* ]]
}

# is_open NOMBRE: está cargado, o su programa sigue abierto sin launchd: porque está terminando, o porque alguien lo abrió
# a mano.
is_open() {
  ! agent $1 || return 0
  [[ $1 != update && $'\n'$(ps -axo uid=,comm= 2>/dev/null) == *$'\n'[[:space:]]#${UID}[[:space:]]##"$RUNS[$1]"($'\n'*|) ]]
}

# stop_agents: detiene los tres y espera a que terminen, porque launchctl vuelve antes. Falla si alguno sigue: deja
# cuáles en REPLY.
stop_agents() {
  local name
  local -a left
  local -F deadline
  for name in $AGENTS; do
    ! agent $name || launchctl bootout "gui/$UID/$ID.$name" > /dev/null 2>&1
  done
  deadline=$(( EPOCHREALTIME + STOP_LIMIT ))
  while true; do
    left=()
    for name in $AGENTS; do ! is_open $name || left+=("$NAMES[$name]"); done
    REPLY=${(j:, :)left}
    [[ -n $REPLY ]] || return 0
    (( EPOCHREALTIME < deadline )) || return 1
    pause 0.2
  done
}

# state ORDEN…: lo que dejó la vigilancia, con state.py. No cambia nada.
state() { "$PYTHON" -I -B "$INSTALL/state.py" "$DATA" "$@" 2>/dev/null; }

[[ -z $SYS || ! -r $MACGUARD_TEST_ROOT/overrides.zsh ]] || source "$MACGUARD_TEST_ROOT/overrides.zsh"  # en las pruebas
