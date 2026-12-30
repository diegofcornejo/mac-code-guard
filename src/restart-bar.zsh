#!/bin/zsh -f
# Vuelve a cargar el ícono después de una actualización: primero apaga el que está andando, espera a que su proceso
# termine y después carga el nuevo. Lo corre la ventana antes de cerrarse, en su propia sesión:
#
#   /bin/zsh -f "/Library/Application Support/MacCodeGuard/restart-bar.zsh"
#
# No usa `launchctl kickstart -k`: sobre un programa que cambió, macOS lo rechaza con «Launch Constraint Violation» y el
# ícono se queda con el proceso viejo. Con `bootout` y `bootstrap`, launchd vuelve a leer el programa del disco.
#
# Sale con:
#   0  el ícono quedó cargado
#   1  no se pudo cargar, o el anterior no terminó de cerrarse. Dice qué hacer

setopt extended_glob
unset EPOCHREALTIME EPOCHSECONDS  # si el que lo abrió trae una así, zsh no pone su reloj
zmodload zsh/datetime zsh/zselect
HERE=${0:A:h}
source "$HERE/lib/common.zsh" 2>/dev/null || {
  print -ru2 -- 'No se volvió a cargar el ícono: a mac-code-guard le falta una parte. Vuelve a instalarlo.'
  exit 1
}

ID=dev.maccodeguard
PLIST=$SYS/Library/LaunchAgents/$ID.bar.plist
DOMAIN=gui/$UID
BAR=$ROOT_DIR/MacCodeGuardBar.app/Contents/MacOS/MacCodeGuardBar

# Tiempos, en segundos: lo que puede tardar el ícono anterior en cerrarse, y las veces que se intenta cargar el nuevo.
STOP_LIMIT=20
LOAD_TRIES=5

# pause SEGUNDOS: también con fracciones. zselect cuenta en centésimas enteras, y con «50.» no espera nada.
pause() {
  integer hundredths=$(( $1 * 100 ))
  zselect -t $hundredths
}

# cargado: launchd tiene el agente.
cargado() { launchctl print "$DOMAIN/$ID.bar" > /dev/null 2>&1 }

# corriendo: el proceso del ícono sigue abierto aunque launchd ya lo haya soltado, porque está terminando.
corriendo() {
  [[ $'\n'$(ps -axo uid=,comm= 2>/dev/null) == *$'\n'[[:space:]]#${UID}[[:space:]]##"$BAR"($'\n'*|) ]]
}

[[ -z $SYS || ! -r $MACGUARD_TEST_ROOT/overrides.zsh ]] || source "$MACGUARD_TEST_ROOT/overrides.zsh"  # en las pruebas

if [[ ! -f $PLIST ]]; then
  print -ru2 -- "No se volvió a cargar el ícono: falta «$PLIST». Vuelve a instalar mac-code-guard."
  exit 1
fi

# Si no estaba cargado, bootout sale con error y da igual: el bootstrap de abajo lo carga.
launchctl bootout "$DOMAIN/$ID.bar" > /dev/null 2>&1

# launchd dice que lo sacó antes de que el proceso termine, y con el anterior abierto el nuevo no carga.
typeset -F deadline=$(( EPOCHREALTIME + STOP_LIMIT ))
while cargado || corriendo; do
  if (( EPOCHREALTIME >= deadline )); then
    print -ru2 -- 'No se reinició el ícono: el anterior no termina de cerrarse. Cierra tu sesión y vuelve a entrar, o reinicia la Mac.'
    exit 1
  fi
  pause 0.2
done

# Recién sacado el anterior, launchd puede rechazar el primero: se reintenta, y si no, se dice qué hacer.
integer try
for (( try = 1; try <= LOAD_TRIES; try++ )); do
  launchctl bootstrap "$DOMAIN" "$PLIST" > /dev/null 2>&1 && exit 0
  (( try < LOAD_TRIES )) && pause 1
done
print -ru2 -- 'No se volvió a cargar el ícono. Cierra tu sesión y vuelve a entrar, o reinicia la Mac. Si sigue igual, vuelve a instalar mac-code-guard.'
exit 1
