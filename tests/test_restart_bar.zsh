# Pruebas de src/restart-bar.zsh, el script que vuelve a cargar el ícono después de actualizar. launchd, ps y el reloj
# son simulados: ninguna toca al agente de verdad.

same() {
  [[ $1 == "$2" ]] && return
  print -r -- "Es:"$'\n'"$1"$'\n'"Y no:"$'\n'"$2"
  return 1
}

# botar: una Mac simulada con mac-code-guard instalado, para restart-bar.zsh. Deja en $T:
#   asked        lo que se pidió a launchctl, y «ps» por cada vez que el script miró los procesos
#   loaded/bar   el agente está cargado. Tiene su pid
#   fails        cuántas veces más falla bootstrap
#   stays        cuántas veces más launchctl print lo sigue viendo, después de bootout
#   processes    lo que dice `ps -axo uid=,comm=`; con proc.left, cuántas veces más lo dice
#   overrides    esperas cortas, como las de tests/install.zsh
botar() {
  make_home
  mkdir -p "$T/loaded" "$T/root/Library/LaunchAgents"
  PLIST=$T/root/Library/LaunchAgents/dev.maccodeguard.bar.plist
  BAR="$T/root/Library/Application Support/MacCodeGuard/MacCodeGuardBar.app/Contents/MacOS/MacCodeGuardBar"
  print '<plist/>' > "$PLIST"
  : > "$T/asked"
  : > "$T/processes"
  print 0 > "$T/fails"
  print 0 > "$T/stays"
  touch "$T/loaded/bar"
  script launchctl "T='$T'"'
    echo "launchctl $*" >> "$T/asked"
    case $1 in
      print)
        [ -e "$T/loaded/bar" ] || { echo "Could not find service" >&2; exit 113; }
        if [ -e "$T/leaving" ]; then
          left=$(cat "$T/leaving")
          [ "$left" -gt 1 ] && echo $((left - 1)) > "$T/leaving" || rm "$T/leaving" "$T/loaded/bar"
        fi ;;
      bootout)
        [ -e "$T/loaded/bar" ] || exit 3
        stays=$(cat "$T/stays")
        if [ "$stays" -gt 0 ]; then echo "$stays" > "$T/leaving"; else rm "$T/loaded/bar"; fi ;;
      bootstrap)
        fails=$(cat "$T/fails")
        if [ "$fails" -gt 0 ]; then echo $((fails - 1)) > "$T/fails"; exit 5; fi
        [ -e "$3" ] && [ ! -e "$T/loaded/bar" ] || exit 5
        echo 102 > "$T/loaded/bar" ;;
      kickstart) exit 99 ;;
    esac'
  script ps "T='$T'"'
    echo ps >> "$T/asked"
    case $* in
      "-axo uid=,comm=")
        [ -s "$T/processes" ] || exit 0
        cat "$T/processes"
        if [ -s "$T/proc.left" ]; then
          left=$(cat "$T/proc.left")
          [ "$left" -gt 1 ] && echo $((left - 1)) > "$T/proc.left" || rm "$T/proc.left" "$T/processes"
        fi ;;
      *) exit 1 ;;
    esac'
  print -rl -- 'pause() { zselect -t 5; }' 'STOP_LIMIT=1' > "$T/overrides.zsh"
}

# reiniciar ARGUMENTO…: corre restart-bar.zsh como la persona, sin Terminal. Deja lo que imprimió en OUT y su código en CODE.
reiniciar() {
  CODE=0
  OUT=$(cd "$T/home" && env -i HOME="$T/home" USER=persona PATH="$T/bin:/usr/bin:/bin" MACGUARD_TEST_ROOT="$T" \
    /bin/zsh -f "$REPO/src/restart-bar.zsh" "$@" 2>&1 < /dev/null) || CODE=$?
}

# Sacar el ícono anterior con bootout, esperar a que termine, y recién entonces cargar el nuevo. Nunca kickstart.
test_restart_takes_out_waits_and_loads() {
  botar
  print 2 > "$T/stays"
  reiniciar
  exits 0
  same "$OUT" ''
  same "$(<"$T/asked")" "launchctl bootout gui/$UID/dev.maccodeguard.bar
launchctl print gui/$UID/dev.maccodeguard.bar
launchctl print gui/$UID/dev.maccodeguard.bar
launchctl print gui/$UID/dev.maccodeguard.bar
ps
launchctl bootstrap gui/$UID $PLIST"
}

# launchd suelta el agente antes de que el proceso termine: sin esperar, el nuevo puede no cargar.
test_restart_waits_for_the_old_process() {
  botar
  print -r -- "  $UID $BAR" > "$T/processes"
  print 2 > "$T/proc.left"  # el proceso sigue dos veces más, y después termina
  reiniciar
  exits 0
  same "$(<"$T/asked")" "launchctl bootout gui/$UID/dev.maccodeguard.bar
launchctl print gui/$UID/dev.maccodeguard.bar
ps
launchctl print gui/$UID/dev.maccodeguard.bar
ps
launchctl print gui/$UID/dev.maccodeguard.bar
ps
launchctl bootstrap gui/$UID $PLIST"
}

# Si el anterior no termina, no se carga otro encima: se dice qué hacer.
test_restart_when_the_old_process_never_ends() {
  botar
  print -r -- "  $UID $BAR" > "$T/processes"
  reiniciar
  exits 1
  says 'No se reinició el ícono: el anterior no termina de cerrarse.' 'Cierra tu sesión' 'reinicia la Mac'
  not grep -q '^launchctl bootstrap' "$T/asked"
  local polls=$(grep -c '^ps$' "$T/asked")
  (( polls > 1 )) || { print -r -- "No esperó a que terminara: lo miró $polls veces"; return 1; }
}

test_restart_without_the_plist() {
  botar
  rm "$PLIST"
  reiniciar
  exits 1
  says "No se volvió a cargar el ícono: falta «$PLIST»." 'Vuelve a instalar mac-code-guard.'
  same "$(<"$T/asked")" ''
}

# bootout sale con error si no estaba cargado, y da igual: hay que cargarlo.
test_restart_when_it_was_not_loaded() {
  botar
  rm "$T/loaded/bar"
  reiniciar
  exits 0
  same "$(<"$T/asked")" "launchctl bootout gui/$UID/dev.maccodeguard.bar
launchctl print gui/$UID/dev.maccodeguard.bar
ps
launchctl bootstrap gui/$UID $PLIST"
  same "$(<"$T/loaded/bar")" 102 "quedó cargado"
}

# Con el agente recién sacado, launchd puede rechazar el primero: se reintenta.
test_restart_retries_when_bootstrap_fails_once() {
  botar
  print 1 > "$T/fails"
  reiniciar
  exits 0
  same "$(<"$T/asked")" "launchctl bootout gui/$UID/dev.maccodeguard.bar
launchctl print gui/$UID/dev.maccodeguard.bar
ps
launchctl bootstrap gui/$UID $PLIST
launchctl bootstrap gui/$UID $PLIST"
  same "$(<"$T/loaded/bar")" 102 "quedó cargado"
}

test_restart_gives_up_when_bootstrap_keeps_failing() {
  botar
  print 5 > "$T/fails"
  reiniciar
  exits 1
  says 'No se volvió a cargar el ícono.' 'Cierra tu sesión' 'reinicia la Mac' 'vuelve a instalar mac-code-guard'
  same "$(grep -c '^launchctl bootstrap' "$T/asked")" 5
  same "$(ls "$T/loaded")" '' "no quedó cargado"
}

# La actualización reinicia el ícono con el script: `kickstart -k` sobre un programa que cambió lo rechaza macOS, y el
# ícono quedaba con el proceso viejo. La app vieja ya no reinicia por su cuenta: lo hace quien instala.
test_the_installer_restarts_with_the_script() {
  same "$(grep -rn '"kickstart"' "$REPO/app" || true)" ''
  same "$(grep -c 'restart-bar.zsh' "$REPO/src/repos/update_install.py")" 1
  same "$(grep -c 'start_new_session=True' "$REPO/src/repos/update_install.py")" 1
  same "$(grep -c -- '--bar-will-restart' "$REPO/src/repos/update_install.py")" 1
  same "$(grep -rn 'spawnDetached\|restartBarWords' "$REPO/app" || true)" ''
}
