# Pruebas de install/uninstall.zsh, que corre como la persona, sola y con uninstall-root.zsh. Sobre una Mac simulada.

source "$REPO/tests/install.zsh"

# last_order: corre la orden que mostró uninstall.zsh, sin sudo.
last_order() {
  local line=${(M)${(f)OUT}:#*sudo -k*}
  [[ $line == '  sudo -k /bin/zsh -f '* ]] || { print -r -- "No muestra la orden: $OUT"; return 1; }
  as_root "${(@Q)${(z)line}[5,-1]}"
}

# --- Las dos juntas ---

test_uninstall_leaves_no_files() {
  mac
  mkdir -p "$T/home/"{Library/Caches,Library/Preferences/pnpm}
  print -rl -- '//registry.npmjs.org/:_authToken=secreto' > "$T/home/.npmrc"
  print 'export A=1' > "$T/home/.zshrc"
  local before=$(contents "$SYSTEM") mine=$(contents "$T/home")
  stage
  install_root
  exits 0
  session
  mkdir -p "$DATA"
  person "$REPO/install/setup-user.zsh"
  person "$REPO/install/start.zsh"
  exits 0
  mkdir -p "$T/home/Library/Caches/mac-code-guard-build/stage"
  touch "$DATA/.oculto" "$DATA/otro"
  person "$INSTALLED/install/uninstall.zsh" --remove-protections
  exits 0
  says 'se detuvieron' 'se borraron' "«$DATA/respaldos»" 'contraseñas de npm' 'Acceso total al disco' 'Terminales'
  same "$(cd "$T/loaded" && print -r -- *(N))" ''
  same "$(asked | grep defaults)" 'defaults delete ID.bar'
  same "$(cd "$DATA" && print -r -- *(DN))" respaldos
  grep -rq secreto "$DATA/respaldos"
  last_order
  exits 0
  says 'Listo: ya no están'
  same "$(contents "$SYSTEM")" "$before"
  rm -r "$DATA"
  same "$(contents "$T/home")" "$mine"
}

test_uninstall_shows_and_removes_own_list() {
  working
  person "$REPO/install/uninstall.zsh" --keep-protections
  exits 0
  says 'Esto lo agregaste tú' '  - mi-sitio.com' '  - ~/.config/alias.zsh'
  grep -q mi-sitio.com "$HOSTS"
  last_order
  exits 0
  [[ ! -e $INSTALLED ]]
  same "$(<"$HOSTS")" $'127.0.0.1 localhost\n10.0.0.7 impresora # la mía'
}

test_uninstall_twice() {
  working
  person "$REPO/install/uninstall.zsh" --keep-protections
  exits 0
  person "$REPO/install/uninstall.zsh" --keep-protections
  exits 0
  last_order
  exits 0
  local before=$(snapshot "$SYSTEM") part
  SCRIPT=$REPO/install/uninstall-root.zsh uninstall_root
  exits 0
  unchanged "$before"
  person "$REPO/install/uninstall.zsh" --remove-protections
  exits 0
  says 'No queda nada más que quitar'
  lacks sudo
  # Con cualquiera de las partes, todavía falta la orden.
  for part in "$INSTALLED" "$INSTALLED.new" "$LAUNCH/$ID.bar.plist"; do
    touch "$part"
    person "$REPO/install/uninstall.zsh" --remove-protections
    says 'Falta el último paso' 'sudo -k /bin/zsh -f'
    rm "$part"
  done
  print '# mac-code-guard inicio' >> "$HOSTS"
  person "$REPO/install/uninstall.zsh" --remove-protections
  says 'Falta el último paso' 'sudo -k /bin/zsh -f'
}

# --- El último paso, sin copiar la orden ---

# ready [CÓDIGO]: mac-code-guard andando, y la persona es administradora. sudo anota lo que recibe, corre CÓDIGO y no pide nada.
ready() {
  working
  stub id 'staff admin everyone'
  rm -f "$T/sudo"
  script sudo "for word; do printf '[%s]' \"\$word\"; done >> '$T/sudo'
${1-}"
}
sudo_got() {
  local got=
  [[ ! -e $T/sudo ]] || got=$(<"$T/sudo")
  same "$got" "$1"
}

QUESTION='¿Hacerlo ahora? macOS te pedirá la contraseña o la huella. [s/N]'
GONE='Listo: mac-code-guard ya no está en esta Mac.'

test_last_step_can_run_here() {
  ready 'shift; exec "$@"'
  answering $'s\n' "$REPO/install/uninstall.zsh" --keep-protections
  exits 0
  says "$QUESTION" 'Listo: ya no están' "$GONE"
  lacks 'Pega esto'
  sudo_got "[-k][/bin/zsh][-f][$INSTALLED/install/uninstall-root.zsh]"
  [[ ! -e $INSTALLED ]]
  same "$(cd "$LAUNCH" && print -r -- *(DN))" zz.otra.plist
}

# Lo mismo con la copia instalada, que se borra mientras corre.
test_the_installed_copy_removes_itself() {
  ready 'shift; exec "$@"'
  answering $'s\n' "$INSTALLED/install/uninstall.zsh" --keep-protections
  exits 0
  says "$GONE"
  [[ ! -e $INSTALLED ]]
}

test_last_step_is_shown_if_not_wanted() {
  local answer
  for answer in $'n\n' $'\n' $'\x04'; do
    ready
    answering "$answer" "$REPO/install/uninstall.zsh" --keep-protections
    exits 0
    says "$QUESTION" 'Pega esto' "sudo -k /bin/zsh -f '$INSTALLED/install/uninstall-root.zsh'"
    lacks "$GONE"
    sudo_got ''
  done
}

test_last_step_is_shown_if_sudo_fails() {
  ready 'echo "sudo: 3 incorrect password attempts" >&2; exit 1'
  answering $'s\n' "$REPO/install/uninstall.zsh" --keep-protections
  exits 0
  says '3 incorrect password attempts' 'No se terminó el último paso. Arriba dice por qué.' 'Pega esto' \
    "sudo -k /bin/zsh -f '$INSTALLED/install/uninstall-root.zsh'"
  lacks "$GONE"
}

# El 3 de uninstall-root.zsh: no queda nada, y otra persona tiene su sesión abierta.
test_last_step_with_another_session_is_done() {
  ready 'exit 3'
  answering $'s\n' "$REPO/install/uninstall.zsh" --keep-protections
  exits 0
  says "$GONE"
  lacks 'Pega esto' 'No se terminó'
}

# Lo de la persona ya se quitó: sin la orden, no sabría qué falta. También si aprieta Ctrl+C cuando sudo pide la contraseña.
test_ctrl_c_still_shows_the_last_step() {
  ready
  answering $'\x03' "$REPO/install/uninstall.zsh" --keep-protections
  exits 130
  says "$QUESTION" 'Pega esto' "sudo -k /bin/zsh -f '$INSTALLED/install/uninstall-root.zsh'"
  sudo_got ''
  ready 'printf "Password: "; sleep 30'
  answering $'s\n\x03' "$REPO/install/uninstall.zsh" --keep-protections
  exits 130
  says 'Pega esto' "sudo -k /bin/zsh -f '$INSTALLED/install/uninstall-root.zsh'"
  lacks "$GONE"
  # Cuando ese paso ya empezó, ninguna tecla lo corta: si terminó, no falta nada.
  ready 'trap "" INT; printf "Password: "; sleep 1; exit 0'
  answering $'s\n\x03' "$REPO/install/uninstall.zsh" --keep-protections
  exits 0
  says "$GONE"
  lacks 'Pega esto'
}

# not_offered TEXTO…: la persona contestó lo demás, y nadie le preguntó por el último paso.
not_offered() {
  says "$@" 'sudo -k /bin/zsh -f'
  lacks '¿Hacerlo ahora?'
  sudo_got ''
}

test_last_step_is_not_offered() {
  ready
  person "$REPO/install/uninstall.zsh" --keep-protections  # sin Terminal, como un agente
  exits 0
  not_offered 'Pega esto'
  ready
  stub id 'staff everyone'
  answering '' "$REPO/install/uninstall.zsh" --keep-protections
  exits 0
  not_offered 'Pega esto'
  ready
  print '# mío' >> "$T/home/.npmrc"
  chmod 400 "$T/home/.npmrc"
  answering '' "$REPO/install/uninstall.zsh" --remove-protections
  exits 1
  not_offered 'Mal: no se pudo deshacer todo'
  ready
  rm "$INSTALLED/install/uninstall-root.zsh"
  answering '' "$REPO/install/uninstall.zsh" --keep-protections
  exits 0
  not_offered "'$REPO/install/uninstall-root.zsh'"
  # Dañada, y es ella misma la que corre, como desde el botón.
  ready
  rm "$INSTALLED/install/install-root.zsh"
  answering $'n\n' "$INSTALLED/install/uninstall.zsh" --keep-protections
  exits 0
  not_offered 'Pega esto'
}

# Sin la vigilancia y sin una palabra, la persona creería que no cambió nada.
test_ctrl_c_halfway_says_how_to_go_on() {
  local program
  for program in launchctl defaults; do  # al detener los agentes, y con los datos ya borrados
    ready
    [[ ! -e $T/bin/$program ]] || mv "$T/bin/$program" "$T/bin/$program.real"
    script $program "case \$1 in bootout | delete) printf 'espera: ' > /dev/tty; sleep 30 ;; esac
exec '$T/bin/$program.real' \"\$@\""
    answering $'\x03' "$REPO/install/uninstall.zsh" --keep-protections
    exits 130
    says 'Quedó a medias, y la vigilancia puede estar apagada.' "zsh '$REPO/install/uninstall.zsh'"
    lacks '¿Hacerlo ahora?' 'Pega esto'
    mv "$T/bin/$program.real" "$T/bin/$program"
    person "$REPO/install/uninstall.zsh" --keep-protections
    exits 0
    says 'Pega esto'
    [[ ! -e $DATA/events.jsonl ]]
  done
}

# Lo que abre la app. La Terminal lo corre directamente, sea cual sea el shell de la persona: por eso va con su propio zsh.
test_the_terminal_can_open_the_uninstaller() {
  working
  local file=$INSTALLED/install/uninstall.command before
  same "$(/usr/bin/stat -f %Lp "$file")" 755
  same "$(head -1 "$file")" '#!/bin/zsh -f'
  before=$(home_and_mac)
  person -c '"$0"' "$file"  # sin Terminal ni opción, uninstall.zsh no cambia nada
  exits 2
  says --keep-protections --remove-protections
  same "$(home_and_mac)" "$before"
  answering $'n\n\n' -c '"$0"' "$file"
  exits 0
  says '¿Quitar también esas protecciones?' "sudo -k /bin/zsh -f '$INSTALLED/install/uninstall-root.zsh'"
}

# La Terminal termina la sesión de un .command con él, y según sus ajustes también cierra la ventana: hay que alcanzar a
# leer, y un comando que quedó pendiente se pega en otra.
test_the_window_waits_until_it_is_read() {
  # opened RESPUESTAS: la persona pulsa el botón, y contesta en la Terminal.
  opened() { answering "$1" -c '"$0"' "$INSTALLED/install/uninstall.command"; }
  ready 'shift; exec "$@"'
  opened $'n\ns\n\n'  # y se borra mientras corre
  exits 0
  says "$GONE" 'Aprieta Intro para terminar:'
  lacks '⌘N'
  [[ ! -e $INSTALLED ]]
  ready
  opened $'n\nn\n\n'
  exits 0
  says 'Pega esto' '⌘N' "zsh '$INSTALLED/install/uninstall.zsh'" 'Aprieta Intro para terminar:'
  # Ctrl+C es para el desinstalador: la ventana sigue, con lo que falta.
  ready
  opened $'n\n\x03\n'
  exits 130
  says 'Pega esto' '⌘N' "zsh '$INSTALLED/install/uninstall.zsh'" 'Aprieta Intro para terminar:'
}

# --- uninstall.zsh ---

test_protections_of_npm_stay_unless_asked() {
  working
  grep -q '^min-release-age=7' "$T/home/.npmrc"
  person "$REPO/install/uninstall.zsh" --keep-protections
  exits 0
  grep -q '^min-release-age=7' "$T/home/.npmrc"
  grep -q 604800 "$T/home/.bunfig.toml"
  not grep -q MacCodeGuard "$T/home/.zshrc"
}

# nothing_changed PROGRAMA…: después de correrlo, todo sigue igual y los agentes siguen andando.
home_and_mac() { snapshot "$SYSTEM"; snapshot "$T/home"; print -r -- "$T/loaded/"*; asked; }

test_questions_come_first() {
  working
  local before=$(home_and_mac)
  person "$REPO/install/uninstall.zsh"  # sin Terminal ni opción
  exits 2
  says --keep-protections --remove-protections
  same "$(home_and_mac)" "$before"
  answering $'\x03' "$REPO/install/uninstall.zsh"  # Ctrl+C
  exits 130
  same "$(home_and_mac)" "$before"
  answering $'\x04' "$REPO/install/uninstall.zsh"  # Ctrl+D
  exits 2
  says 'No cambió nada.'
  same "$(home_and_mac)" "$before"
  local -a args
  for args in --x '--keep-protections x' '--keep-protections --remove-protections'; do
    person "$REPO/install/uninstall.zsh" ${=args}
    exits 2
    says 'Uso: zsh'
  done
  same "$(home_and_mac)" "$before"
  answering $'\n' "$REPO/install/uninstall.zsh"
  exits 0
  grep -q '^min-release-age=7' "$T/home/.npmrc"
}

test_answer_yes_removes_the_protections() {
  working
  answering $'s\n' "$REPO/install/uninstall.zsh"
  exits 0
  says '¿Quitar también esas protecciones?'
  [[ ! -e $T/home/.npmrc ]] || not grep -q min-release-age "$T/home/.npmrc"
}

# choose DÍAS ANTES: lo que pasa cuando la persona elige en la ventana.
choose() {
  "$PYTHON" -I -B "$INSTALLED/lib/wait_days.py" "$INSTALLED/etc/wait-days" set $1
  person "$INSTALLED/mac-code-guard.zsh" --update-wait $2
  exits 0
}

# Lo que eligió se conserva al actualizar, y al desinstalar se reconoce como nuestro.
test_uninstall_undoes_the_chosen_wait() {
  installed
  session
  mkdir -p "$DATA" "$T/home/Library/Preferences/pnpm"
  print -rl -- '# mío' 'min-release-age=2 ; eran 2' > "$T/home/.npmrc"
  print -rl -- 'a: 1' > "$T/home/Library/Preferences/pnpm/config.yaml"
  print -rl -- '# mío' 'npmAuthToken: x' > "$T/home/.yarnrc.yml"
  local before=$(contents "$T/home/Library/Preferences") mine=$(<"$T/home/.npmrc")
  person "$REPO/install/setup-user.zsh"
  exits 0
  choose 30 7
  choose 3 30
  install_root
  exits 0
  person "$REPO/install/setup-user.zsh"
  exits 0
  grep -qx 'min-release-age=3 ; eran 2' "$T/home/.npmrc"
  grep -qx 'minimumReleaseAge: 4320' "$T/home/Library/Preferences/pnpm/config.yaml"
  grep -qx 'minimumReleaseAge = 259200' "$T/home/.bunfig.toml"
  same "$(<"$T/home/.yarnrc.yml")" $'# mío\nnpmAuthToken: x\nnpmMinimalAgeGate: 4320\nenableScripts: false'
  person "$REPO/install/uninstall.zsh" --remove-protections
  exits 0
  same "$(<"$T/home/.npmrc")" "$mine"
  same "$(contents "$T/home/Library/Preferences")" "$before"
  [[ ! -e $T/home/.bunfig.toml ]]
  same "$(<"$T/home/.yarnrc.yml")" $'# mío\nnpmAuthToken: x'
}

test_the_question_says_the_chosen_wait() {
  working
  local chosen text
  for chosen text in 1 '1 día' 30 '30 días' 7 '7 días' 0 '7 días'; do
    print -r -- $chosen > "$INSTALLED/etc/wait-days"
    answering $'\x04' "$REPO/install/uninstall.zsh"
    exits 2
    says "npm, pnpm, bun y yarn 4.10 o más nuevo esperan $text antes de instalar una versión nueva," \
      'y npm y yarn 2 o más nuevo no corren los scripts de los paquetes sin permiso.'
  done
}

test_open_alert_comes_first() {
  working
  watch_says 1 alerta 8 x y 'Hay un archivo del malware' x y
  watch_now
  local before=$(home_and_mac) option
  person "$REPO/install/uninstall.zsh" --keep-protections
  exits 3
  says 'Hay alertas abiertas:' '  - Hay un archivo del malware' \
    'Antes de desinstalar, guarda el registro: cuenta qué pasó, y desinstalar lo borra.' 'en su Terminal'
  same "$(home_and_mac)" "$before"
  answering $'no\nn\n' "$REPO/install/uninstall.zsh" --keep-protections
  exits 3
  says 'No cambió nada.'
  same "$(home_and_mac)" "$before"
  answering $'no\n\x04' "$REPO/install/uninstall.zsh" --keep-protections
  exits 3
  same "$(home_and_mac)" "$before"
  # Una alerta cuenta aunque alguien la haya marcado como revisada.
  "$PYTHON" -I -B "$REPO/src/lib/events.py" "$DATA" review \
    $("$PYTHON" -I -B "$REPO/src/lib/events.py" "$DATA" pending | sed -n 's/.*"key": "\([^"]*\)".*/\1/p')
  person "$REPO/install/uninstall.zsh" --keep-protections
  exits 3
  touch "$T/home/ocupado"
  answering $'relativa/x\n~/ocupado\n/no/existe/x\n~/copia del registro\ns\n' "$REPO/install/uninstall.zsh" --keep-protections
  exits 0
  says 'ruta completa' 'Ya hay algo en' 'No se pudo guardar en' 'la copia está en'
  same "$(<"$T/home/ocupado")" ''
  grep -q 'Hay un archivo del malware' "$T/home/copia del registro"
  same "$(/usr/bin/stat -f %Lp "$T/home/copia del registro")" 600
  [[ ! -e $DATA/events.jsonl ]]
}

# Desconectarse de internet termina la conexión de una alerta, pero no la resuelve.
test_alert_that_ended_comes_first_too() {
  working
  watch_says 1 alerta 1 x y 'Hay una conexión' x y
  watch_now
  watch_says 1
  watch_now
  person "$REPO/install/uninstall.zsh" --keep-protections
  exits 3
  says 'Hay alertas abiertas:' '  - Ya no se ve, y nadie la revisó: Hay una conexión'
  "$PYTHON" -I -B "$REPO/src/lib/events.py" "$DATA" review \
    $("$PYTHON" -I -B "$REPO/src/lib/events.py" "$DATA" pending | sed -n 's/.*"key": "\([^"]*\)".*/\1/p')
  person "$REPO/install/uninstall.zsh" --keep-protections
  exits 0
}

test_unreadable_alerts_need_confirmation() {
  working
  print hola > "$DATA/open.json"
  person "$REPO/install/uninstall.zsh" --keep-protections
  exits 3
  says 'No se pudo leer si hay una alerta'
  answering $'\ns\n' "$REPO/install/uninstall.zsh" --keep-protections
  exits 0
  [[ -s $T/home/mac-code-guard-registro.jsonl ]]
}

test_an_agent_that_does_not_end_stops_it() {
  working
  print 1000 > "$T/stays"
  local before=$(snapshot "$T/home")
  person "$REPO/install/uninstall.zsh" --remove-protections
  exits 1
  says 'No se pudo detener' 'No se borró nada'
  same "$(snapshot "$T/home")" "$before"
  # launchd ya no lo tiene, pero su programa sigue abierto. El de otra persona no importa.
  print 0 > "$T/stays"
  printf '  501 /sbin/x\n%5d %s\n' $UID "$INSTALLED/MacCodeGuardBar.app/Contents/MacOS/MacCodeGuardBar" > "$T/processes"
  person "$REPO/install/uninstall.zsh" --remove-protections
  exits 1
  says 'No se pudo detener esto: el ícono.'
  same "$(snapshot "$T/home")" "$before"
  printf '%5d %s\n' $(( UID + 1 )) "$INSTALLED/MacCodeGuardBar.app/Contents/MacOS/MacCodeGuardBar" > "$T/processes"
  person "$REPO/install/uninstall.zsh" --remove-protections
  exits 0
}

test_data_that_is_a_link_is_not_followed() {
  working
  mv "$DATA" "$T/ajena"
  ln -s "$T/ajena" "$DATA"
  local before=$(snapshot "$T/ajena")
  answering $'no\ns\n' "$REPO/install/uninstall.zsh" --keep-protections
  exits 1
  says "«$DATA» tiene que ser una carpeta tuya"
  same "$(snapshot "$T/ajena")" "$before"
}

# Quien las dejó y vuelve a instalar las puede quitar después: lo que se anotó al ponerlas se queda con ellas.
test_protections_that_stayed_can_be_removed_later() {
  working
  person "$REPO/install/uninstall.zsh" --keep-protections
  exits 0
  says 'se borraron el registro y los demás datos'
  same "$(print -rl -- "$DATA/"*(DN:t))" $'protections.json\nrespaldos'
  person "$REPO/install/setup-user.zsh"  # vuelve a instalar
  exits 0
  says '~/.npmrc: ya tenía todo.'
  person "$REPO/install/uninstall.zsh" --remove-protections
  exits 0
  lacks 'no había nada que quitar'
  local name
  for name in .npmrc Library/Preferences/pnpm/config.yaml .bunfig.toml .yarnrc.yml; do
    [[ ! -e $T/home/$name ]] || not grep -iE 'release-?age|allow-?scripts|AgeGate|enableScripts' "$T/home/$name"
  done
  [[ ! -e $DATA/protections.json ]]
}

# Sin protections.json no se sabría qué había antes: los datos se quedan para intentarlo otra vez.
test_data_stays_if_a_file_could_not_be_changed() {
  working
  print x > "$DATA/respaldos"  # sin poder guardar una copia antes, no se cambia nada
  person "$REPO/install/uninstall.zsh" --remove-protections
  exits 1
  says 'Mal: no se pudo deshacer todo' 'corre esto otra vez'
  [[ -e $DATA/protections.json ]]
  grep -q MacCodeGuard "$T/home/.zshrc"
  rm "$DATA/respaldos"
  person "$REPO/install/uninstall.zsh" --remove-protections
  exits 0
  [[ ! -e $DATA/protections.json ]]
}

# Lo mismo si es el archivo de la persona el que no se deja cambiar.
test_data_stays_until_every_protection_is_undone() {
  local file name
  for file in .npmrc Library/Preferences/pnpm/config.yaml .bunfig.toml .yarnrc.yml; do
    mac
    working
    print '# mío' >> "$T/home/$file"
    chmod 400 "$T/home/$file"
    person "$REPO/install/uninstall.zsh" --remove-protections
    exits 1
    says "~/$file: no se puede escribir" 'Mal: no se pudo deshacer todo' 'corre esto otra vez'
    lacks 'se borraron el registro'
    [[ -e $DATA/protections.json ]]
    chmod 600 "$T/home/$file"
    person "$REPO/install/uninstall.zsh" --remove-protections
    exits 0
    [[ ! -e $DATA/protections.json ]]
    for name in .npmrc Library/Preferences/pnpm/config.yaml .bunfig.toml .yarnrc.yml; do
      [[ ! -e $T/home/$name ]] || not grep -iE 'release-?age|allow-?scripts|AgeGate|enableScripts' "$T/home/$name"
    done
    same "$(<"$T/home/$file")" '# mío'
  done
}

# La línea de ~/.zshrc no necesita el registro: sin él también se sabe cuál es.
test_a_line_of_zshrc_does_not_keep_the_data() {
  working
  chmod 400 "$T/home/.zshrc"
  person "$REPO/install/uninstall.zsh" --remove-protections
  exits 1
  says '~/.zshrc: no se puede escribir' 'se borraron el registro y los demás datos'
  [[ ! -e $DATA/protections.json ]]
  chmod 600 "$T/home/.zshrc"
  person "$REPO/install/uninstall.zsh" --remove-protections
  exits 0
  not grep -q MacCodeGuard "$T/home/.zshrc"
}

test_damaged_copy_is_uninstalled_from_the_clone() {
  local damage
  for damage in 'rm -r "$INSTALLED/lib"' 'rm "$INSTALLED/install/uninstall-root.zsh"' ': > "$INSTALLED/install/install-root.zsh"' \
    'rm -r "$INSTALLED"' 'mv "$INSTALLED" "$INSTALLED.new"'; do
    working
    eval "$damage"
    person "$REPO/install/uninstall.zsh" --keep-protections
    exits 0
    says "sudo -k /bin/zsh -f '$REPO/install/uninstall-root.zsh'"
    last_order
    exits 0
    same "$(cd "$SUPPORT" && print -r -- *(DN))" 'Otra App'
    same "$(cd "$LAUNCH" && print -r -- *(DN))" zz.otra.plist
    not grep -q mac-code-guard "$HOSTS"
  done
}

# --- La imagen del sandbox ---

# a_container: un programa `container` simulado, con esas imágenes. Anota lo que le piden en $T/container.
a_container() {
  print -rl -- "$@" > "$T/images"
  : > "$T/container"
  script container "T='$T'"'
    echo "$*" >> "$T/container"
    case "$1 $2" in
      "system status") [ ! -e "$T/stopped" ] ;;
      "system start") [ ! -e "$T/broken" ] && rm -f "$T/stopped" ;;
      "system stop") touch "$T/stopped" ;;
      "system df") echo "{\"images\": {\"sizeInBytes\": $(($(grep -c . "$T/images") * 1200000000))}}" ;;
      "image list") cat "$T/images" ;;
      "image delete") grep -vxF "$3" "$T/images" > "$T/left"; mv "$T/left" "$T/images" ;;
      *) exit 1 ;;
    esac'
}

test_the_sandbox_image_is_deleted() {
  working
  a_container alpine:3.22 mac-code-guard-sandbox:0123456789ab
  mkdir -p "$T/home/Library/Caches/mac-code-guard-sandbox"
  print x > "$T/home/Library/Caches/mac-code-guard-sandbox/mac-code-guard-sandbox_0123456789ab.tar"
  person "$INSTALLED/install/uninstall.zsh" --keep-protections
  exits 0
  says 'Bien: se borró la imagen del sandbox' '1,2 GB' 'Apple container sigue instalado' 'container builder delete --force'
  same "$(<"$T/images")" alpine:3.22
  [[ ! -e $T/home/Library/Caches/mac-code-guard-sandbox ]]
}

test_without_a_sandbox_image_nothing_is_said() {
  working
  a_container alpine:3.22
  person "$REPO/install/uninstall.zsh" --keep-protections
  exits 0
  lacks sandbox 'Apple container'
  same "$(<"$T/images")" alpine:3.22
}

test_a_sandbox_image_that_stays_does_not_stop_the_uninstall() {
  working
  a_container mac-code-guard-sandbox:0123456789ab
  touch "$T/stopped" "$T/broken"
  person "$REPO/install/uninstall.zsh" --keep-protections
  exits 0
  says 'Nota: no se pudo mirar si quedó la imagen del sandbox' 'container image list' 'sudo -k' 'se borraron el registro'
  lacks 'Mal:'
}
