#!/bin/zsh -f
# Comprueba que lo instalado esté completo y funcionando, y que siga así después de cerrar la sesión. No cambia nada, y
# dice cómo está cada cosa:
#
#   zsh install/verify.zsh
#
# Se corre desde el clon con el que se instaló, porque compara los archivos instalados con los de ahí.
#
# Sale con:
#   0  todo está bien
#   1  algo no lo está. Lo dice en las líneas «Mal:», con lo que hay que hacer
#   2  la orden está mal escrita

source "${0:A:h}/shared.zsh" || exit 1
source "$LIB/indicators.zsh" 2>/dev/null && source "$LIB/checks.zsh" 2>/dev/null ||
  quit 1 'Al clon le falta una parte. Tráelo otra vez con git y vuelve a correr esto.'

CLONE=${INSTALL:h}
AGAIN='Vuelve a instalar desde el clon, empezando por build.zsh.'
OWNER=0
[[ -z $SYS ]] || OWNER=$EUID

# check_agent NOMBRE: está cargado, desde nuestro archivo, corre lo que se instaló, y va a volver al abrir la sesión.
# Falla si algo de eso no se cumple.
check_agent() {
  local name=$1 code said started
  local -a installed
  if turned_off $name; then  # mientras no se cierre la sesión, parece que todo sigue bien
    bad "alguien apagó $NAMES[$name] en Ajustes → General → Ítems de inicio y extensiones, así que no vuelve al abrir tu sesión. Enciéndelo ahí, en la lista de lo que puede correr en segundo plano, y corre install/start.zsh."
    return 1
  fi
  if ! agent $name; then
    bad "$NAMES[$name] no está en marcha. Corre install/start.zsh."
    return 1
  fi
  if [[ $AGENT[path] != "$PLISTS/$ID.$name.plist" || $AGENT[program] != "$RUNS[$name]" ]]; then
    bad "$NAMES[$name] no corre lo que se instaló, sino «${(V)AGENT[program]-}». Corre install/start.zsh. Si se repite, otro programa pudo tomar su lugar: $WHO_DID_IT"
    return 1
  fi
  # Al actualizar, el ícono nuevo se carga al terminar: mientras tanto sigue abierto el anterior y es lo esperado.
  if [[ $name == bar && $BAR_WILL_RESTART == 1 ]]; then
    good 'el ícono se vuelve a cargar al terminar la actualización.'
    return
  fi
  if [[ $name == update ]]; then
    code=${AGENT[last exit code]-}
    if [[ $AGENT[state] == running || $code == ('(never exited)'|0) ]]; then
      good "$NAMES[$name] corre cada 6 horas."
      return
    fi
    bad "$NAMES[$name] terminó mal la última vez, con ${(V)code:-un código desconocido}. Corre install/start.zsh. Si se repite, vuelve a instalar."
    return 1
  fi
  [[ $AGENT[state] != running || $AGENT[pid] != <1-> ]] || said=$(TZ=UTC0 ps -o lstart=,comm= -p $AGENT[pid] 2>/dev/null)
  # La hora en que empezó, y no cuánto lleva: eso cambia mientras la Mac contesta. En UTC ninguna hora se repite.
  started=${(M)said##[A-Z][a-z][a-z] [A-Z][a-z][a-z] [ 0-9][0-9] [0-9:]## <2000->}
  if [[ -z $started || ${${said#$started}##[[:space:]]#} != "$RUNS[$name]" ]] ||
    ! started=$(TZ=UTC0 strftime -r '%a %b %e %T %Y' $started 2>/dev/null); then
    bad "$NAMES[$name] cargó, pero no está en marcha. Corre install/start.zsh."
    return 1
  fi
  # La ruta es la misma en todas las versiones: solo la hora dice cuál corre. etc/python se escribe en cada instalación.
  zstat -A installed +mtime -- "$ROOT_DIR/etc/python" 2>/dev/null
  if (( started < ${installed[1]:-0} )); then
    bad "$NAMES[$name] todavía corre la versión de antes de la última instalación. Corre install/start.zsh. Si se repite, vuelve a instalar."
    return 1
  fi
  good "$NAMES[$name] está en marcha."
}

# check_watch: la vigilancia contesta y pudo ver todo. Si no tiene el permiso de Acceso total al disco, lo dice como nota:
# ese permiso solo hace falta para vigilar tu navegador, y el paso a paso está en Recomendaciones.
check_watch() {
  local -a said=(${=$(state watch)})
  local lines seen line
  if [[ $#said != 3 ]]; then
    bad 'no se pudo leer lo que dice la vigilancia. Corre install/start.zsh.'
    return
  fi
  if (( EPOCHSECONDS - said[1] > ANSWER_AGE )); then
    bad 'la vigilancia no contesta desde hace rato. Corre install/start.zsh.'
    return
  fi
  if (( said[1] > EPOCHSECONDS )); then
    bad 'lo último que dijo la vigilancia tiene una fecha del futuro, así que no cuenta. Mira que la Mac tenga bien la hora y corre install/start.zsh.'
    return
  fi
  case $said[2] in
    yes) good 'la vigilancia contesta y tiene el permiso de Acceso total al disco.' ;;
    no)
      browser_watch_on
      if [[ $BROWSER_WATCH == on ]]; then note "$NO_PERMISSION_ON"; else note "$NO_PERMISSION_OFF"; fi ;;
    *) note "$UNKNOWN_PERMISSION" ;;  # no se sabe: nunca decir que no tiene el permiso
  esac
  if ! lines=$(state unread) || ! seen=$(state unread_seen); then
    bad 'no se pudo leer lo que la vigilancia tiene pendiente. Corre: mac-code-guard --request check, y después esto otra vez.'
  elif [[ -n $lines$seen ]]; then
    for line in ${(f)lines}; do
      bad "«$line». Míralo con: mac-code-guard --pending"
    done
    for line in ${(f)seen}; do  # `--pending` no muestra lo que alguien ya revisó
      bad "«$line». Míralo en «Registro», en la ventana que abre el ícono."
    done
  elif [[ $said[3] != no ]]; then
    bad 'la última revisión quedó incompleta. Corre: mac-code-guard --request check, espera un minuto y vuelve a correr esto. Si se repite, el registro dice qué faltó.'
  else
    good 'la vigilancia pudo revisar todo.'
  fi
}

# check_lists: en etc/lists solo van las cinco listas, como archivos normales. Que sean de root y sin escritura para otros
# lo dice check_owner, que mira todo lo instalado.
check_lists() {
  local place name
  local -a LISTS=(known.txt pass_through.txt suffixes.txt shared_hosting.txt rdap.txt) wrong=()
  local -a found=("$ROOT_DIR/etc/lists"/*(DN))
  if [[ -e $ROOT_DIR/etc/lists || -L $ROOT_DIR/etc/lists ]] && [[ ! -d $ROOT_DIR/etc/lists ]]; then
    bad "$ROOT_DIR/etc/lists no es una carpeta. Quítalo con sudo y vuelve a instalar desde el clon, empezando por build.zsh."
    return
  fi
  for place in "${found[@]}"; do
    name=${place:t}
    if (( ! ${LISTS[(Ie)$name]} )); then
      wrong+=("${name}: no es una de las cinco listas")
    elif [[ ! -f $place ]]; then
      wrong+=("${name}: no es un archivo normal")
    fi
  done
  if (( $#wrong )); then
    bad "en $ROOT_DIR/etc/lists hay algo que mac-code-guard no lee: ${(Vj:; :)wrong}. Míralo con sudo y quítalo; si no sabes de dónde salió, $WHO_DID_IT"
  elif (( $#found )); then
    good 'las listas actualizadas son las que mac-code-guard lee.'
  fi
}

# check_owner: solo root puede cambiar lo instalado, ni desde adentro ni desde una carpeta de arriba. Para esas, la regla
# es la del paso de administrador, que se carga aparte porque usa los mismos nombres para otras cosas.
check_owner() {
  local found above
  if ! above=$(source "$INSTALL/install-root.zsh" && { trusted_folders || print -r -- "$REPLY Solo root debería poder. $REPAIR" }); then
    bad 'no se pudieron mirar las carpetas donde está instalado. Trae el clon otra vez con git y vuelve a correr esto.'
    return
  elif [[ -n $above ]]; then
    bad "$above"
    return
  fi
  local -a ours=("$ROOT_DIR" "$PLISTS/$ID."${^AGENTS}.plist)
  if ! found=$(/usr/bin/find "${ours[@]}" '(' ! -uid $OWNER -o -perm +022 -o -acl -o -type l ')' -print 2>&1); then
    bad "no se pudieron mirar todos los archivos instalados. $AGAIN"
  elif [[ -n $found ]]; then
    bad "otro programa podría cambiar «${(V)${found%%$'\n'*}}», y solo root debería poder. $AGAIN"
  else
    good 'solo root puede cambiar lo instalado.'
  fi
}

# check_python: el Python que anotó la instalación se puede correr, y nada en lo instalado está compilado. Python corre un
# archivo compilado en lugar del código que está al lado, así que comparar el código no alcanza.
check_python() {
  local compiled
  saved_python > /dev/null ||
    bad "el Python que anotó la instalación ya no se puede correr, casi siempre porque se actualizaron las Command Line Tools de Apple. $AGAIN"
  compiled=$(/usr/bin/find "$ROOT_DIR" '(' -iname __pycache__ -o -iname '*.pyc' ')' -print -quit 2>/dev/null)
  [[ -z $compiled ]] ||
    bad "hay Python compilado, en «${(V)compiled}», y mac-code-guard nunca lo instala: $WHO_DID_IT Cuando lo sepas, v${AGAIN#V}"
}

# check_files: lo instalado es lo del clon. No compara las apps, que se compilan en cada Mac, ni etc/, ni COMMIT, que puede
# faltar. Lo compilado de Python que haya en el clon no cuenta, porque no se instala. El análisis de repositorios
# (src/repos/, con sus módulos, datos y receta) se compara entero aquí, como el resto de src/.
check_files() {
  local item name
  local -a other
  local -aU known=(MacCodeGuard{,Bar}.{app,srchash} VERSION COMMIT install etc)
  if [[ ! -r $ROOT_DIR/VERSION || "$(<"$ROOT_DIR/VERSION")" != "$(<"$CLONE/VERSION")" ]]; then
    bad "la versión instalada no es la del clon, que es la $(<"$CLONE/VERSION"). $AGAIN"
  else
    good "está instalada la versión $(<"$CLONE/VERSION"), la misma del clon."
  fi
  for item in "$CLONE/src/"^(.DS_Store|__pycache__|*.pyc)(DN) "$CLONE/install"; do
    known+=(${item:t})
    diff -rq -x .DS_Store -x __pycache__ -x '*.pyc' "$item" "$ROOT_DIR/${item:t}" > /dev/null 2>&1 || other+=(${item:t})
  done
  for item in "$ROOT_DIR/"^(#i)(__pycache__|*.pyc)(DN); do  # eso ya lo dice check_python
    (( $known[(Ie)${item:t}] )) || other+=("${item:t}")
  done
  for name in $AGENTS; do
    cmp -s "$CLONE/launchd/$name.plist" "$PLISTS/$ID.$name.plist" || other+=($ID.$name.plist)
  done
  if (( $#other )); then
    bad "esto no es igual en el clon y en lo instalado: ${(Vj:, :)other}. $AGAIN"
  else
    good 'los archivos instalados son iguales a los del clon.'
  fi
}

# finds CÓDIGO REVISIÓN [LUGAR]: corre una revisión de la vigilancia y, si encuentra eso, lo dice. También si no pudo mirar
# en LUGAR. Sin LUGAR, en ninguno. Falla si no hay nada que decir.
finds() {
  local item
  local -a fields
  FINDINGS=() BLOCKED=()
  $2
  for item in "${FINDINGS[@]}"; do
    fields=("${(@ps:\0:)item}")
    [[ $fields[3] == $1 || ( $fields[3] == blocked && ( -z ${3-} || $fields[4] == "$3" ) ) ]] || continue
    bad "$fields[5]. $fields[6] $fields[7]"
    return
  done
  return 1
}

# other_zshrc: zsh no lee ~/.zshrc en la Terminal de la persona. Deja en REPLY qué hacer.
other_zshrc() {
  local file=${ZDOTDIR-}/.zshrc
  [[ -n ${ZDOTDIR-} && ${file:A} != "${HOME:A}/.zshrc" ]] || return 1
  REPLY="tu Terminal no lee ~/.zshrc, porque ZDOTDIR la lleva a «${(V)file}». Mira que ahí esté la línea que carga MacCodeGuard/shell.zsh: sin ella no hay npm-guard."
}

BAR_WILL_RESTART=0 BEFORE_FINISHING=0
case "$# ${1-}" in
  '0 ') ;;
  '1 --bar-will-restart') BAR_WILL_RESTART=1 ;;
  '1 --not-finished') BEFORE_FINISHING=1 ;;
  *) quit 2 'Uso: zsh install/verify.zsh [--bar-will-restart | --not-finished].' ;;
esac
[[ -d $CLONE/src && -d $CLONE/launchd ]] || quit 1 'Corre el verify.zsh del clon: el de la carpeta instalada no tiene con qué comparar.'
[[ -d $ROOT_DIR ]] || quit 1 'mac-code-guard no está instalado en esta Mac.'
[[ -x $PYTHON ]] || quit 1 'Faltan las Command Line Tools de Apple. Instálalas con «xcode-select --install».'

watching=
! check_agent launcher || watching=1
check_agent bar
check_agent update
[[ -z $watching ]] || check_watch  # lo que contestó otra, o la de antes, no dice nada de la instalada
check_owner
check_lists
check_python
check_files
if finds npm_guard_missing check_supply_chain '~/.zshrc'; then
elif other_shell || other_zshrc; then
  note "$REPLY"
else
  good 'la Terminal carga npm-guard y la orden mac-code-guard.'
fi
finds hosts_unblocked check_hosts_block || good 'esta Mac bloquea los dominios de la lista.'
if is_finished; then
elif (( BAR_WILL_RESTART || BEFORE_FINISHING )); then
  note "$NOT_FINISHED"  # le toca a la persona: ni actualizar ni install.zsh fallaron por eso
else
  bad "$NOT_FINISHED"
fi
note 'las Terminales que ya estaban abiertas siguen con lo anterior. Ciérralas y abre una nueva.'

if alerts=$(state waiting) && [[ -n $alerts ]]; then
  note "hay alertas abiertas: ${alerts//$'\n'/; }. Míralas con: mac-code-guard --pending"
fi
if alerts=$(state reviewed) && [[ -n $alerts ]]; then
  note "hay alertas abiertas, ya marcadas como revisadas: ${alerts//$'\n'/; }. Míralas en «Registro», en la ventana que abre \
el ícono."
fi
if (( RESULT )); then
  print -r -- 'Algo no está bien: mira las líneas que empiezan con «Mal».'
else
  print -r -- 'Todo está instalado y funcionando.'
fi
exit RESULT
