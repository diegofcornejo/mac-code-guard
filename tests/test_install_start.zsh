# Pruebas de install/start.zsh. launchd, `open` y `defaults` son simulados.

source "$REPO/tests/install.zsh"

test_start_loads_the_three_and_opens_nothing() {
  installed
  session
  person "$REPO/install/start.zsh"
  exits 0
  says 'Bien: la vigilancia cargó.' 'Bien: el ícono cargó.' 'Bien: la búsqueda' 'tiene el permiso' 'Terminales'
  same "$(asked)" 'launchctl bootstrap GUI LAUNCH/ID.launcher.plist
launchctl bootstrap GUI LAUNCH/ID.bar.plist
launchctl bootstrap GUI LAUNCH/ID.update.plist'
}

# Lo que sigue se dice aquí: el ícono naranja no explica nada hasta que alguien lo abre.
test_start_says_what_is_left() {
  installed
  session
  person "$REPO/install/start.zsh"
  exits 0
  says 'Nota: falta terminar la instalación.' '«Ver qué falta…»' 'mac-code-guard --finish-install'
  : > "$DATA/baseline.txt"
  person "$REPO/install/start.zsh"
  exits 0
  lacks 'falta terminar' 'Ver qué falta'
}

# Una actualización: primero salen los tres, y uno puede tardar en terminar.
test_start_again_takes_them_out_first() {
  installed
  session
  person "$REPO/install/start.zsh"
  : > "$T/asked"
  print 3 > "$T/stays"
  print 2 > "$T/fails"
  person "$REPO/install/start.zsh"
  exits 0
  same "$(asked)" 'launchctl bootout GUI/ID.launcher
launchctl bootout GUI/ID.bar
launchctl bootout GUI/ID.update
launchctl bootstrap GUI LAUNCH/ID.launcher.plist
launchctl bootstrap GUI LAUNCH/ID.launcher.plist
launchctl bootstrap GUI LAUNCH/ID.launcher.plist
launchctl bootstrap GUI LAUNCH/ID.bar.plist
launchctl bootstrap GUI LAUNCH/ID.update.plist'
}

test_start_when_one_does_not_end() {
  installed
  session
  person "$REPO/install/start.zsh"
  : > "$T/asked"
  print 1000 > "$T/stays"
  person "$REPO/install/start.zsh"
  exits 1
  says 'No se pudo detener' 'la vigilancia, el ícono'
  not grep bootstrap "$T/asked"
}

# Sin Acceso total al disco la instalación no se detiene: la vigilancia contesta y no se abre nada.
test_start_without_the_permission_says_the_watch_answers() {
  installed
  session
  watch_says 0
  person "$REPO/install/start.zsh"
  exits 0
  says 'Bien: la vigilancia cargó.' 'Bien: el ícono cargó.' 'la vigilancia contesta' \
    'El permiso de Acceso total al disco no hace falta para el resto' 'solo para vigilar tu navegador, que está apagado' \
    'Recomendaciones' 'muestra el paso a paso para darlo' 'Terminales'
  lacks 'Falta el permiso' 'Acceso completo al disco' 'Eludir protecciones' 'Mal:' 'no tiene el permiso'
  not grep '^open' "$T/asked"
  same "$(<"$DATA/browser-watch")" off
}

# Con la vigilancia de navegadores encendida y sin el permiso, la instalación no falla: el paso a paso está en Recomendaciones.
test_start_with_browser_watch_on_and_without_the_permission() {
  installed
  session
  mkdir -p "$DATA"
  print on > "$DATA/browser-watch"
  watch_says 0
  person "$REPO/install/start.zsh"
  exits 0
  says 'la vigilancia contesta' 'no tiene el permiso de Acceso total al disco, que hace falta para vigilar tu navegador' \
    'Recomendaciones' 'está el paso a paso para darlo'
  lacks 'Mal:' 'que está apagado'
  not grep '^open' "$T/asked"
  same "$(<"$DATA/browser-watch")" on
}

# Lo que dijo la vigilancia antes de detenerla no cuenta.
test_start_does_not_believe_an_old_answer() {
  installed
  session
  watch_now
  print ':' > "$T/watch"
  person "$REPO/install/start.zsh"
  exits 1
  says 'no contesta'
  not grep '^open' "$T/asked"
  # Tampoco si la hora de la Mac estaba adelantada.
  status_is_from -172800
  person "$REPO/install/start.zsh"
  exits 1
  says 'no contesta'
}

# Al arrancar todavía no sabe si tiene el permiso: hay que esperar a que lo diga.
test_start_waits_until_the_watch_knows() {
  installed
  session
  local knows=$(<"$T/watch")
  print -r -- "${knows/--fda 1/--fda unknown}
(sleep 0.5; ${knows/$'\n'/}) > /dev/null 2>&1 &" > "$T/watch"
  person "$REPO/install/start.zsh"
  exits 0
  says 'tiene el permiso de Acceso total al disco'
  not grep '^open' "$T/asked"
}

# Contesta y no lo sabe: no es que no conteste, ni que falte el permiso.
test_start_when_the_watch_cannot_tell_the_permission() {
  installed
  session
  person "$REPO/install/start.zsh"
  exits 0
  watch_says unknown
  : > "$T/asked"
  person "$REPO/install/start.zsh"
  exits 0
  says 'Bien: la vigilancia cargó.' 'la vigilancia contesta, pero no pudo saber si tiene el permiso de Acceso total al disco' \
    'que solo hace falta para vigilar tu navegador' 'Recomendaciones' 'está el paso a paso para darlo' "$OUR_FAULT"
  lacks 'no contesta' 'Falta el permiso' 'Mal:' 'Bien: la vigilancia contesta y tiene'
  not grep '^open' "$T/asked"
}

# Las demás pruebas cambian `pause` y los límites para no esperar. Estas dos usan los de verdad.
test_pause_waits_what_it_is_told() {
  mac
  mkdir "$T/tmp"
  real_pauses become_person "$REPO/install/start.zsh"
}
test_start_with_the_real_waits() {
  installed
  session
  local knows=$(<"$T/watch")
  rm "$T/overrides.zsh"
  print 101 > "$T/loaded/launcher"
  print 2 > "$T/stays"  # tarda en terminar,
  print 1 > "$T/fails"  # en cargar otra vez
  print -r -- "${knows/--fda 1/--fda unknown}
(sleep 0.5; ${knows/$'\n'/}) > /dev/null 2>&1 &" > "$T/watch"  # y en saber si tiene el permiso
  CODE=0
  OUT=$(cd "$T/home" && become_person "$REPO/install/start.zsh" 2> "$T/errors" < /dev/null) || CODE=$?
  exits 0
  says 'tiene el permiso de Acceso total al disco'
  same "$(<"$T/errors")" ''
}

test_start_with_an_agent_turned_off() {
  installed
  session
  print update > "$T/off"
  person "$REPO/install/start.zsh"
  exits 1
  says 'Mal: macOS no deja correr la búsqueda' 'Ítems de inicio' 'Bien: la vigilancia cargó.' 'tiene el permiso'
  print launcher > "$T/off"
  person "$REPO/install/start.zsh"
  exits 1
  says 'no deja correr la vigilancia' 'Bien: el ícono cargó.'
  : > "$T/off"
  print 1000 > "$T/fails"
  person "$REPO/install/start.zsh"
  exits 1
  says 'la vigilancia no cargó' 'con tu sesión abierta'
  lacks 'Ítems de inicio'
}

test_start_without_restarting_bar() {
  installed
  session
  person "$REPO/install/start.zsh" --no-bar
  exits 0
  says 'Bien: la vigilancia cargó.' 'Bien: la búsqueda' 'tiene el permiso'
  same "$(asked)" 'launchctl bootstrap GUI LAUNCH/ID.launcher.plist
launchctl bootstrap GUI LAUNCH/ID.update.plist'
}

test_start_wrong_use_and_not_installed() {
  installed
  session
  person "$REPO/install/start.zsh" --x
  exits 2
  mv "$LAUNCH/$ID.bar.plist" "$T"
  person "$REPO/install/start.zsh"
  exits 1
  says 'install-root.zsh'
  same "$(<"$T/asked")" ''
}

# La primera vez que arranca deja elegido si se vigila el navegador, según el permiso que tiene la vigilancia.
test_start_chooses_browser_watch_once() {
  installed
  session
  person "$REPO/install/start.zsh"
  exits 0
  same "$(<"$DATA/browser-watch")" on
  same "$(/usr/bin/stat -f %Lp "$DATA/browser-watch")" 600
  same "$(/usr/bin/stat -f %Lp "$DATA")" 700
  # Ya está elegida: correrlo otra vez no la vuelve a escribir.
  local before=$(inode "$DATA/browser-watch")
  person "$REPO/install/start.zsh"
  exits 0
  same "$(inode "$DATA/browser-watch")" "$before"
  # Sin permiso queda apagada; y si la vigilancia no lo sabe, también.
  rm "$DATA/browser-watch"
  watch_says 0
  person "$REPO/install/start.zsh"
  exits 0
  same "$(<"$DATA/browser-watch")" off
  rm "$DATA/browser-watch"
  watch_says unknown
  person "$REPO/install/start.zsh"
  exits 0
  same "$(<"$DATA/browser-watch")" off
  # Si la vigilancia no contesta, no se inventa nada.
  rm "$DATA/browser-watch"
  print ':' > "$T/watch"
  person "$REPO/install/start.zsh"
  exits 1
  says 'no contesta'
  [[ ! -e $DATA/browser-watch && ! -L $DATA/browser-watch ]]
}

# Lo que la persona ya eligió no lo cambia una actualización, ni con permiso ni sin él.
test_start_does_not_change_an_existing_browser_watch() {
  installed
  session
  mkdir -p "$DATA"
  print off > "$DATA/browser-watch"
  local before=$(inode "$DATA/browser-watch")
  person "$REPO/install/start.zsh"
  exits 0
  same "$(<"$DATA/browser-watch")" off
  same "$(inode "$DATA/browser-watch")" "$before"
  print on > "$DATA/browser-watch"
  before=$(inode "$DATA/browser-watch")
  watch_says 0
  person "$REPO/install/start.zsh"
  exits 0
  same "$(<"$DATA/browser-watch")" on
  same "$(inode "$DATA/browser-watch")" "$before"
}
