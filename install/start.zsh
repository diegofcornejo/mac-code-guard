#!/bin/zsh -f
# Pone en marcha lo que instaló el paso de administrador: la vigilancia, el ícono y la búsqueda de versiones nuevas.
#
#   zsh install/start.zsh
#
# Si ya estaban andando, los detiene y los vuelve a cargar, para que corran con lo nuevo. Después espera a que la
# vigilancia diga si tiene el permiso de Acceso total al disco. Solo si no lo tiene, abre Ajustes y muestra en Finder la
# app que hay que agregar.
# La primera vez que corre deja guardado si se vigila el navegador: encendido si la vigilancia tiene el permiso, apagado
# si no lo tiene o no lo sabe. Si la persona ya eligió, no lo cambia.
#
# Sale con:
#   0  todo está andando y con el permiso
#   1  algo no cargó, o la vigilancia no contesta o no sabe si tiene el permiso. Dice qué hacer
#   2  la orden está mal escrita
#   3  todo está andando, pero falta el permiso. Después de darlo, hay que correr esto otra vez

source "${0:A:h}/shared.zsh" || exit 1

LAUNCHER=$ROOT_DIR/MacCodeGuard.app
SETTINGS='x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles'

# load NOMBRE: carga ese agente, con varios intentos.
load() {
  local try
  for (( try = 1; try <= LOAD_TRIES; try++ )); do
    launchctl bootstrap "gui/$UID" "$PLISTS/$ID.$1.plist" > /dev/null 2>&1
    ! agent $1 || return 0
    pause 1
  done
  return 1
}

# wait_for_answer HORA: espera a que la vigilancia guarde algo después de HORA. Deja en REPLY si tiene el permiso: yes o no,
# o unknown si contestó y nunca lo supo. Falla si no contesta. Una fecha del futuro es de antes, de cuando la Mac tenía mal
# la hora.
wait_for_answer() {
  local -a said
  local -F deadline=$(( EPOCHREALTIME + ANSWER_LIMIT ))
  REPLY=
  while (( EPOCHREALTIME < deadline )); do
    said=(${=$(state watch)})  # hora, permiso, si quedó incompleta
    if (( ${said[1]:-0} > $1 && said[1] <= EPOCHSECONDS )); then
      REPLY=$said[2]
      [[ $REPLY == unknown ]] || return 0
    fi
    pause 0.5
  done
  [[ -n $REPLY ]]
}

# choose_browser_watch PERMISO: si la persona todavía no eligió si se vigila su navegador, lo deja elegido según lo que
# dijo la vigilancia: encendido si tiene el permiso, apagado si no lo tiene o no lo sabe. Si ya eligió, no lo toca.
choose_browser_watch() {
  [[ ! -e $DATA/browser-watch && ! -L $DATA/browser-watch ]] || return 0
  local command=disable
  [[ $1 == yes ]] && command=enable
  "$PYTHON" -I -B "$CODE/lib/browser_watch.py" $command > /dev/null 2>&1 ||
    note 'no se pudo guardar si se vigila tu navegador. Puedes encenderlo o apagarlo en Recomendaciones.'
}

NO_BAR=0
if [[ $# == 1 && $1 == --no-bar ]]; then
  NO_BAR=1
elif (( $# )); then
  quit 2 'Uso: zsh install/start.zsh [--no-bar].'
fi
[[ -x $PYTHON ]] || quit 1 'Faltan las Command Line Tools de Apple. Instálalas con «xcode-select --install» y vuelve a correr esto.'
for name in $AGENTS; do
  [[ -f $PLISTS/$ID.$name.plist && -f $ROOT_DIR/VERSION ]] ||
    quit 1 'mac-code-guard no está instalado, o le falta una parte. Primero va el paso de administrador, install-root.zsh.'
done
(( ! NO_BAR )) || AGENTS=(launcher update)

stop_agents || quit 1 "No se pudo detener lo que estaba andando: $REPLY. Cierra tu sesión, vuelve a entrar y corre esto otra vez."
since=$EPOCHSECONDS
while (( EPOCHSECONDS <= since )); do pause 0.1; done  # la vigilancia guarda la hora sin fracciones

for name in $AGENTS; do
  if load $name; then
    good "$NAMES[$name] cargó."
  elif turned_off $name; then
    bad "macOS no deja correr $NAMES[$name], porque alguien apagó eso en Ajustes → General → Ítems de inicio y extensiones. Enciéndelo ahí, en la lista de lo que puede correr en segundo plano, y vuelve a correr esto."
  else
    bad "$NAMES[$name] no cargó. Corre esto en la Terminal, con tu sesión abierta en la Mac. Si ya lo hiciste, reinicia la Mac y corre install/verify.zsh."
  fi
done
note 'las Terminales que ya estaban abiertas siguen con lo anterior. Ciérralas y abre una nueva.'
agent launcher || exit 1

if ! wait_for_answer $since; then
  bad 'la vigilancia no contesta. Espera un minuto y corre install/verify.zsh, que dice qué pasa.'
  exit 1
fi
choose_browser_watch "$REPLY"
case $REPLY in
  yes)
    good 'la vigilancia tiene el permiso de Acceso total al disco.'
    exit RESULT ;;
  unknown)
    bad "$UNKNOWN_PERMISSION"
    exit 1 ;;
esac
# Los nombres de macOS van como salen en España, en Latinoamérica y en inglés: la Mac puede estar en cualquiera de los tres.
print -r -- "Falta el permiso de Acceso total al disco (Full Disk Access). También se llama Acceso completo al disco. Solo lo puedes dar tú:
  1. En la ventana de Ajustes que se acaba de abrir, busca MacCodeGuard en la lista. Si no está, arrástrala desde la
     ventana de Finder que también se abrió. Si ya estaba, quítala con el botón «−» y agrégala otra vez.
  2. Actívala. Si sale una ventana que habla de carpetas, toca estos botones, en este orden:
       Eludir protecciones del sistema o Invalidar protecciones del sistema (Bypass System Protections)
       OK, en cada uno de los tres puntos
       Activar acceso total al disco o Activar acceso completo al disco (Turn On Full Disk Access)
  3. Confirma con tu contraseña (Modify Settings). Si después sale Salir y volver a abrir (Quit & Reopen), tócalo.
  4. Corre esto otra vez."
open "$SETTINGS" > /dev/null 2>&1 && open -R "$LAUNCHER" > /dev/null 2>&1 ||
  note "no se pudieron abrir las ventanas. Ve a Ajustes → Privacidad y seguridad → Acceso total al disco (System Settings → Privacy & Security → Full Disk Access), y agrega «$LAUNCHER»."
(( ! RESULT )) || exit 1
exit 3
