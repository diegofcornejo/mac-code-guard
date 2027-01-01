# Pruebas de install/verify.zsh: los agentes, la vigilancia y la Terminal. launchd es simulado.

source "$REPO/tests/install.zsh"

test_verify_all_well() {
  working
  local before=$(snapshot "$T/root" && snapshot "$T/home")
  verify
  exits 0
  lacks Mal:
  says 'Bien: la vigilancia está en marcha.' 'Bien: el ícono está en marcha.' 'corre cada 6 horas' 'tiene el permiso' \
    'pudo revisar todo' 'solo root puede cambiar' "la versión $(<"$REPO/VERSION")" 'iguales a los del clon' \
    'carga npm-guard' 'bloquea los dominios' 'Terminales' 'Todo está instalado y funcionando.'
  same "$(snapshot "$T/root" && snapshot "$T/home")" "$before"
  same "$(asked)" ''
}

# Sin la línea base no se nota lo que cambie: decir que todo está bien escondería el paso que falta.
test_verify_says_the_installation_is_not_finished() {
  working
  rm "$DATA/baseline.txt"
  verify
  exits 1
  says 'Mal: falta terminar la instalación.' '«Ver qué falta…»' 'mac-code-guard --finish-install' 'Algo no está bien'
  # Al actualizar desde la app eso no es una falla de la actualización.
  person "$CLONE/install/verify.zsh" --bar-will-restart
  exits 0
  says 'Nota: falta terminar la instalación.' '«Ver qué falta…»'
}

# Sin Acceso total al disco la instalación sigue bien: la vigilancia contesta y el permiso solo hace falta para tu navegador.
test_verify_without_the_permission_and_browser_watch_off() {
  working
  print off > "$DATA/browser-watch"
  watch_says 0
  watch_now
  verify
  exits 0
  lacks Mal: 'Falta el permiso' 'no tiene el permiso de Acceso total al disco' 'Corre install/start.zsh, que muestra cómo darlo'
  says 'la vigilancia contesta' 'El permiso de Acceso total al disco no hace falta para el resto' \
    'solo para vigilar tu navegador, que está apagado' 'Recomendaciones' 'muestra el paso a paso para darlo' \
    'Bien: la vigilancia pudo revisar todo.' 'Todo está instalado y funcionando.'
}

# Con la vigilancia de navegadores encendida y sin el permiso, la instalación no está rota: explica la opción y el paso a paso.
test_verify_without_the_permission_and_browser_watch_on() {
  working
  same "$(<"$DATA/browser-watch")" on
  watch_says 0
  watch_now
  verify
  exits 0
  lacks Mal: 'Falta el permiso'
  says 'la vigilancia contesta' 'no tiene el permiso de Acceso total al disco, que hace falta para vigilar tu navegador' \
    'Recomendaciones' 'está el paso a paso para darlo' 'Todo está instalado y funcionando.'
}

# Contesta y no lo sabe: tampoco es una instalación rota, porque ese permiso solo hace falta para tu navegador.
test_verify_when_the_watch_cannot_tell_the_permission() {
  working
  watch_says unknown
  watch_now
  verify
  exits 0
  lacks Mal: 'Falta el permiso'
  says 'la vigilancia contesta, pero no pudo saber si tiene el permiso' \
    'que solo hace falta para vigilar tu navegador' 'Recomendaciones' 'está el paso a paso para darlo' "$OUR_FAULT" \
    'Todo está instalado y funcionando.'
}

# Con la vigilancia de navegadores apagada y sin Acceso total al disco, --finish-install termina bien. Que la línea base
# quede sin navegadores lo comprueba test_guard.zsh con la vigilancia de verdad.
test_verify_finish_install_without_permission_or_browser_watch() {
  working
  print off > "$DATA/browser-watch"
  watch_says 0
  print -rl -- 'TICK=1 ANSWER_LIMIT=10' > "$T/overrides.zsh"
  # Aquí no corre la vigilancia de verdad: guarda una revisión nueva cada rato y la línea base cuando se la piden.
  (
    repeat 120; do
      [[ ! -e $T/stop-watch ]] || exit 0
      sh "$T/watch" 2>/dev/null
      [[ ! -e $DATA/request-baseline ]] ||
        print -r -- 'LINEA BASE' | "$PYTHON" -I -B "$REPO/src/lib/store.py" "$DATA" write baseline.txt
      sleep 0.1
    done
  ) &
  local fake=$!
  person "$INSTALLED/mac-code-guard.zsh" --finish-install
  touch "$T/stop-watch"
  wait $fake
  exits 0
  says 'Listo: se guardó la línea base y la vigilancia está activa.'
  [[ -f $DATA/baseline.txt ]]
}

test_verify_accepts_the_updated_lists() {
  working
  mkdir -p "$INSTALLED/etc/lists"
  print -r -- 'solo-actualizado.example' > "$INSTALLED/etc/lists/known.txt"
  print -r -- '{"version":1}' > "$INSTALLED/etc/lists.json"
  chmod 755 "$INSTALLED/etc/lists"
  chmod 644 "$INSTALLED/etc/lists/known.txt" "$INSTALLED/etc/lists.json"
  verify
  exits 0
  says 'Todo está instalado y funcionando.'
  lacks Mal:
  uninstall_root
  exits 0
  [[ ! -e $INSTALLED && ! -L $INSTALLED ]]
}

test_verify_says_what_is_wrong_with_the_updated_lists() {
  working
  mkdir -p "$INSTALLED/etc/lists"
  print -r -- 'x' > "$INSTALLED/etc/lists/otra.txt"
  chmod 755 "$INSTALLED/etc/lists"
  chmod 644 "$INSTALLED/etc/lists/otra.txt"
  verify
  exits 1
  says 'otra.txt: no es una de las cinco listas'
  rm "$INSTALLED/etc/lists/otra.txt"
  verify
  exits 0
}

test_verify_says_what_is_wrong_with_the_agents() {
  working
  each_is_wrong \
    'rm "$T/loaded/launcher"' 'print 101 > "$T/loaded/launcher"' 'la vigilancia no está en marcha' \
    'print waiting > "$T/state.bar"' 'rm "$T/state.bar"' 'el ícono cargó, pero no está en marcha' \
    'print 999 > "$T/loaded/bar"' 'print 102 > "$T/loaded/bar"' 'el ícono cargó, pero no está en marcha' \
    'sed -i "" "s|MacCodeGuardBar.app/C|Otra.app/C|" "$T/bin/launchctl"' 'session' 'el ícono no corre lo que se instaló, sino' \
    'sed -i "" "s|\$LAUNCH/dev|/tmp/dev|" "$T/bin/launchctl"' 'session' \
      'Corre install/start.zsh. Si se repite, otro programa pudo tomar su lugar: '"$AUTHOR" \
    'print 78: EX_CONFIG > "$T/exit.update"; print waiting > "$T/state.update"' 'rm "$T/exit.update" "$T/state.update"' \
      'terminó mal la última vez, con 78' \
    'print launcher > "$T/off"' ': > "$T/off"' 'alguien apagó la vigilancia en Ajustes' \
    'print bar > "$T/off"' ': > "$T/off"' 'alguien apagó el ícono en Ajustes' \
    'print update > "$T/off"; rm "$T/loaded/update"' ': > "$T/off"; print 103 > "$T/loaded/update"' 'alguien apagó la búsqueda' \
    'print $(( $(date +%s) - 7384 )) > "$T/started.launcher"' 'rm "$T/started.launcher"' 'la vigilancia todavía corre la versión de antes' \
    'print $(( $(date +%s) - 86409 )) > "$T/started.bar"' 'rm "$T/started.bar"' 'el ícono todavía corre la versión de antes' \
    'BLOCKED_SECTIONS=6 watch_says 1 aviso 6 blocked Chrome "No se pudo leer Chrome: macOS no lo permite" x y; watch_now' 'watch_says 1; watch_now' \
      '«No se pudo leer Chrome: macOS no lo permite»' \
    'watch_says 1 info 3 check_failed x "Una revisión falló" x y; watch_now' 'watch_says 1; watch_now' \
      'quedó incompleta. Corre: mac-code-guard --request check, espera un minuto y vuelve a correr esto. Si se repite, el registro dice qué faltó.' \
    'print hola > "$DATA/status.json"' 'watch_now; watch_now' 'no se pudo leer' \
    'print hola > "$DATA/open.json"' 'watch_now; watch_now' 'no se pudo leer lo que la vigilancia tiene pendiente' \
    'mv "$DATA/status.json" "$T"' 'mv "$T/status.json" "$DATA"' 'no contesta desde hace rato' \
    'status_is_from 700' watch_now 'no contesta desde hace rato' \
    'status_is_from -60' watch_now 'una fecha del futuro' \
    'status_is_from -172800' watch_now 'una fecha del futuro'
}

# Una actualización sin start.zsh: siguen andando los programas de antes, desde la misma ruta. Lo que diga esa vigilancia
# no vale: la app nueva todavía no tiene el permiso.
test_verify_after_an_update_without_start() {
  working
  sleep 1.1  # ps no da fracciones
  new_app
  install_root
  exits 0
  says LAUNCHER=replaced
  cp "$REPO/install/build.zsh" "$INSTALLED/install/build.zsh"
  verify
  exits 1
  says 'la vigilancia todavía corre la versión de antes' 'el ícono todavía corre la versión de antes' 'Corre install/start.zsh'
  lacks 'tiene el permiso' 'pudo revisar todo'
  person "$CLONE/install/start.zsh"
  verify
  exits 0
}

# Solo cuenta la hora en que empezó cada programa, y no cuánto tarda la Mac en contestar. La hora se escribe igual en cualquier
# lugar del mundo, también el día en que cambia.
test_verify_compares_when_each_program_started() {
  working
  local installed=1793511000 seconds code zone  # 1 de noviembre de 2026: esa hora se repite en Nueva York
  "$PYTHON" -I -c 'import os, sys; os.utime(sys.argv[1], (int(sys.argv[2]),) * 2)' "$INSTALLED/etc/python" $installed
  print $installed > "$T/started.launcher"
  for zone in America/New_York Asia/Tokyo; do
    WITH=(TZ=$zone)
    for seconds code in -90000 1  -3600 1  -1 1  0 0  1 0  3600 0  90000 0; do
      print $(( installed + seconds )) > "$T/started.bar"
      verify
      (( CODE == code )) || { print -r -- "En $zone, el ícono empezó $seconds s después de instalar"; exits $code; }
    done
  done
}

test_verify_on_a_slow_mac() {
  working
  print 2 > "$T/slow"
  verify
  exits 0
  local installed=$(stat -f %m "$INSTALLED/etc/python")
  print $(( installed - 1 )) > "$T/started.launcher"
  print $(( installed - 1 )) > "$T/started.bar"
  verify
  exits 1
  says 'la vigilancia todavía corre la versión de antes' 'el ícono todavía corre la versión de antes'
}

# Lo que hay en ~/.zshrc está bien, pero la Terminal de la persona no lo lee.
test_verify_when_the_terminal_does_not_read_zshrc() {
  working
  WITH=(SHELL=/bin/bash)
  verify
  exits 0
  says 'Nota: tu Terminal usa bash'
  lacks 'la Terminal carga npm-guard'
  mkdir "$T/zsh"
  WITH=(ZDOTDIR="$T/zsh")
  verify
  exits 0
  says "Nota: tu Terminal no lee ~/.zshrc, porque ZDOTDIR la lleva a «$T/zsh/.zshrc»"
  lacks 'la Terminal carga npm-guard'
  WITH=(ZDOTDIR="$T/home/")
  verify
  exits 0
  says 'Bien: la Terminal carga npm-guard'
}

test_verify_mentions_an_open_alert() {
  working
  watch_says 1 alerta 8 x y 'Hay un archivo del malware' x y
  watch_now
  verify
  exits 0
  says 'Nota: hay alertas abiertas: Hay un archivo del malware' 'mac-code-guard --pending'
  watch_says 1
  watch_now
  verify
  says 'Nota: hay alertas abiertas: Ya no se ve, y nadie la revisó: Hay un archivo del malware'
}

# `--pending` no muestra las que alguien ya revisó: mandar ahí a buscarlas haría creer que no hay nada.
test_verify_says_where_to_see_a_reviewed_alert() {
  working
  local -a first=(alerta 8 x y 'Hay un archivo del malware' x y) second=(alerta 9 x y 'Se abrió un dominio' x y)
  local seen='Nota: hay alertas abiertas, ya marcadas como revisadas: Hay un archivo del malware. Míralas en «Registro», '
  watch_says 1 $first
  watch_now
  LIB=$REPO/src/lib review_all
  verify
  exits 0
  says "$seen"
  lacks --pending
  watch_says 1 $first $second
  watch_now
  verify
  exits 0
  says "$seen" 'Nota: hay alertas abiertas: Se abrió un dominio. Míralas con: mac-code-guard --pending'
}

# Lo mismo con lo que no se pudo leer: revisado, `--pending` ya no lo muestra, y sigue sin poder leerse.
test_verify_says_where_to_see_what_was_reviewed_and_cannot_be_read() {
  working
  local -a chrome=(aviso 6 blocked Chrome 'No se pudo leer Chrome: macOS no lo permite' x y)
  local -a brave=(aviso 6 blocked Brave 'No se pudo leer Brave: macOS no lo permite' x y)
  local seen='Mal: «No se pudo leer Chrome: macOS no lo permite». Míralo en «Registro», en la ventana que abre el ícono.'
  BLOCKED_SECTIONS=6 watch_says 1 $chrome
  watch_now
  verify
  exits 1
  says 'Mal: «No se pudo leer Chrome: macOS no lo permite». Míralo con: mac-code-guard --pending'
  LIB=$REPO/src/lib review_all
  verify
  exits 1
  says "$seen"
  lacks --pending
  BLOCKED_SECTIONS=6 watch_says 1 $chrome $brave
  watch_now
  verify
  exits 1
  says "$seen" 'Mal: «No se pudo leer Brave: macOS no lo permite». Míralo con: mac-code-guard --pending'
}

# Al actualizar, la comprobación corre cuando el ícono viejo todavía está abierto: se va a reiniciar justo después.
# No tiene que marcarlo como instalación rota, pero sí seguir comprobando a los otros agentes.
test_verify_accepts_a_bar_that_will_restart() {
  working
  print $(( $(date +%s) - 86409 )) > "$T/started.bar"
  verify
  exits 1
  says 'el ícono todavía corre la versión de antes'
  person "$CLONE/install/verify.zsh" --bar-will-restart
  exits 0
  says 'Bien: el ícono se vuelve a cargar al terminar la actualización.' 'Todo está instalado y funcionando.'
  lacks Mal: 'todavía corre la versión de antes'
  print $(( $(date +%s) - 86409 )) > "$T/started.launcher"
  person "$CLONE/install/verify.zsh" --bar-will-restart
  exits 1
  says 'la vigilancia todavía corre la versión de antes'
  rm "$T/started.launcher"
  rm "$T/loaded/bar"
  person "$CLONE/install/verify.zsh" --bar-will-restart
  exits 1
  says 'el ícono no está en marcha'
}

test_verify_wrong_use() {
  installed
  session
  person "$REPO/install/verify.zsh" x
  exits 2
  person "$REPO/install/verify.zsh" --bar-will-restart x
  exits 2
  person "$INSTALLED/install/verify.zsh"
  exits 1
  says 'Corre el verify.zsh del clon'
  rm -rf "$INSTALLED"
  person "$REPO/install/verify.zsh"
  exits 1
  says 'no está instalado'
}

# install.zsh comprueba antes de que la persona termine: que falte ese paso no es un fallo, y lo demás sí.
test_verify_before_the_person_finishes() {
  working
  rm "$DATA/baseline.txt"
  person "$CLONE/install/verify.zsh" --not-finished
  exits 0
  says 'Nota: falta terminar la instalación.' 'Todo está instalado y funcionando.'
  lacks Mal:
  rm "$T/loaded/bar"
  person "$CLONE/install/verify.zsh" --not-finished
  exits 1
  says 'Mal:' 'Algo no está bien'
  local -a args
  for args in --otra '--not-finished --bar-will-restart' '--not-finished x'; do
    person "$CLONE/install/verify.zsh" ${=args}
    exits 2
    says 'Uso: zsh install/verify.zsh [--bar-will-restart | --not-finished].'
  done
}
