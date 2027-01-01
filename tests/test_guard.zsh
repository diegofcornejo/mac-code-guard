# El comando mac-code-guard y el ciclo de vigilancia, sobre la Mac simulada de lib.zsh.
#
# Ninguna vigilancia se queda corriendo: da las vueltas de ROUNDS y termina, y a los 60 s la mata una
# alarma. Los tiempos se cambian con `override`, así que nada espera de verdad.

# override CÓDIGO…: mac-code-guard.zsh lo carga al final, y solo si hay MACGUARD_TEST_ROOT.
override() { print -rl -- "$@" > "$T/overrides.zsh"; }

# become_watch: solo en una subshell, que se convierte en la vigilancia. Así no queda un shell que avise cuando termina.
become_watch() {
  HOME="$T/home" MACGUARD_TEST_ROOT="$T" exec /usr/bin/perl -e 'alarm 60; exec @ARGV' \
    /bin/zsh -f "$REPO/src/mac-code-guard.zsh" --watch
}

# watch_command: corre la vigilancia hasta que termina. Deja lo que imprime en OUT.
watch_command() {
  local code=0
  OUT=$(become_watch 2>&1) || code=$?
  in_time $code
  return $code
}

# in_time CÓDIGO: a la vigilancia que terminó con ese código no la mató la alarma.
in_time() {
  (( $1 != 142 )) && return  # 128 + SIGALRM
  print -r -- 'La vigilancia no terminó en 60 s y la mató la alarma'
  return 1
}

# watch VUELTAS [CÓDIGO…]: la vigilancia da esas vueltas seguidas y termina. La primera es completa.
watch() {
  override TICK=1 QUICK_EVERY=1 REST=1 ROUNDS=$1 "${@[2,-1]}"
  watch_command
  silent
}

# start_watch [CÓDIGO…]: la vigilancia queda corriendo y ya hizo su primera revisión completa.
start_watch() {
  # Los límites son holgados para que no falle con la Mac ocupada. Estas pruebas son de los pedidos: sin mirar los
  # navegadores, que es lento.
  override TICK=10 ANSWER_LIMIT=45 'check_native_hosts() { :; }' 'check_browsers() { :; }' "$@"
  become_watch > "$T/watch.txt" 2>&1 &
  WATCH=$!
  wait_until 45 full_checks_done 1
}

stop_watch() {
  local code=0
  kill $WATCH 2>/dev/null || true
  wait $WATCH 2>/dev/null || code=$?
  in_time $code
  OUT=$(<"$T/watch.txt")
  if (( code != 143 )); then  # 128 + SIGTERM: seguía corriendo hasta aquí
    print -r -- "La vigilancia terminó sola con $code${OUT:+. Imprimió: $OUT}"
    return 1
  fi
  silent
}

# La lanzadora no muestra nada, así que lo que salga por ahí es un error que nadie ve.
silent() {
  [[ -z $OUT ]] && return
  print -r -- "La vigilancia imprimió: $OUT"
  return 1
}

# wait_until SEGUNDOS ORDEN…
wait_until() {
  local deadline=$(( EPOCHREALTIME + $1 ))
  shift
  until "$@"; do
    if (( EPOCHREALTIME > deadline )); then
      print -r -- "No pasó a tiempo: $*"
      return 1
    fi
    sleep 0.05
  done
}

# prepare: la Mac simulada, con una marca por cada revisión completa, que es la única que usa la red.
prepare() {
  zmodload zsh/datetime
  setup
  script curl "echo x >> '$T/fulls'; exit 7"
}
full_checks_done() { [[ -f $T/fulls ]] && (( $(wc -l < "$T/fulls") >= $1 )) && [[ -f $DATA/status.json ]]; }
full_checks_were() {
  local count=$(wc -l < "$T/fulls")
  (( count == $1 )) || { print -r -- "Revisiones completas: $count, y debían ser $1"; return 1; }
}

is_gone() { [[ ! -e $1 && ! -L $1 ]]; }
state_is() {
  [[ -f $DATA/status.json && $(<"$DATA/status.json") == *"\"state\": \"$1\""* ]] && return
  print -r -- "Estado: $(cat "$DATA/status.json")"
  return 1
}
is_state() { state_is $1 > /dev/null; }
logged() { grep -F -- "$1" "$DATA/events.jsonl" > /dev/null; }
rc_changed() { "$PYTHON" -I -B "$LIB/rcfiles.py" check --no-save --home "$HOME" --data "$DATA" | grep -a rc_changed > /dev/null; }


# entry CÓDIGO CAMPO: un dato de lo que está pendiente.
entry() {
  run_guard --pending | "$PYTHON" -I -B -c '
import json, sys
print(next(entry[sys.argv[2]] for entry in json.load(sys.stdin) if entry["code"] == sys.argv[1]))' $1 $2
}

# --- --check y --fix ---

# in_use [silent]: alguien tiene un puerto del acceso remoto. También para la vigilancia y lo que corra `guard`.
in_use() {
  remote_access 'Sesión remota' 0 ${1-}
  IN_USE="REMOTE_SERVICES=($REPLY 'Sesión remota')"
  override $IN_USE
}

test_check_without_network() {
  prepare
  network
  guard --check
  exits 0
  says 'Todo limpio'
  in_use
  guard --check
  exits 5
  says 'No se pudo ver si el acceso remoto está encendido' 'la Mac no está en ninguna red' 'la revisión quedó incompleta'
  [[ $OUT != *('Todo limpio'|permiso|'macOS no lo permite'|'falla de mac-code-guard')* ]]
  kill $SERVER
}

# Un puerto que no contesta no es que falte el permiso, ni una falla de mac-code-guard.
test_check_with_a_port_that_does_not_answer() {
  prepare
  in_use silent
  guard --check
  exits 5
  says 'No se pudo ver si el acceso remoto está encendido' 'no contestó a tiempo' 'la revisión quedó incompleta'
  [[ $OUT != *('Todo limpio'|permiso|'macOS no lo permite'|'falla de mac-code-guard')* ]]
  kill $SERVER
}

test_check_exit_code() {
  prepare
  guard --check
  exits 0
  says 'Todo limpio'
  guard
  exits 0
  mkdir ~/.n2
  guard --check
  exits 1
  says ALERTA '11. Otras familias de malware y tareas del editor' 'Hay un archivo de un malware conocido' '~/.n2' \
    "Qué hacer: ${${DO_NOW#?}%?}" '1 alerta'
  [[ $OUT != *'Todo limpio'* ]]
}

test_check_with_only_warnings() {
  prepare
  proxy 10.0.0.1
  guard --check
  exits 0
  says AVISO 'pasa por un proxy' '1 aviso'
  [[ $OUT != *'Todo limpio'* ]]
}

test_check_that_could_not_look_is_not_clean() {
  prepare
  chmod 000 ~/.npmrc
  guard --check
  exits 5
  says '~/.npmrc' 'Acceso total al disco' incompleta
  [[ $OUT != *'Todo limpio'* ]]
  mkdir ~/.n2
  guard --check
  exits 1
  says '~/.npmrc' '~/.n2' incompleta
  rm ~/.zshrc
  mkdir ~/.zshrc
  guard --check
  says 'No se pudo revisar ~/.zshrc: es una carpeta (sección 4)'
}

test_check_with_a_failed_part_is_not_clean() {
  prepare
  override 'check_files() { return 1; }'
  guard --check
  exits 5
  says incompleta check_files
  override "PYTHON=/usr/bin/false"
  guard --check
  exits 5
  says incompleta
}

# Apagada o sin permiso, --check no sale con 5 por los navegadores.
test_check_does_not_need_full_disk_access_when_browser_watch_is_off() {
  prepare
  extension 4
  guard --check
  exits 0
  says 'Todo limpio'
  mkdir -p "$DATA"
  print on > "$DATA/browser-watch"
  guard --check
  exits 0
  says 'Todo limpio'
  mkdir -p "$HOME/Library/Application Support/com.apple.TCC"
  print x > "$HOME/Library/Application Support/com.apple.TCC/TCC.db"
  guard --check
  exits 1
  says 'está cargada desde una carpeta'
}

# Con la vigilancia apagada, --check sale 1 por un hallazgo real de la sección 1, y sin el consejo de permiso.
test_check_with_browser_watch_off_still_alerts_for_the_network() {
  prepare
  connection node 300 104.21.85.56:443
  guard --check
  exits 1
  says ALERTA '1. Red' 'node está conectado a un servidor de un malware conocido'
  [[ $OUT != *'Acceso total al disco'* ]]
}

# La revisión a mano no muestra el permiso faltante por los navegadores apagados, y sí con su vigilancia encendida.
test_check_ignores_browser_blocks_while_browser_watch_is_off() {
  prepare
  override 'full_checks() { blocked 6 "un archivo del navegador"; }'
  guard --check
  exits 0
  says 'Todo limpio'
  [[ $OUT != *'Acceso total al disco'* ]]
  mkdir -p "$DATA"
  print on > "$DATA/browser-watch"
  guard --check
  exits 5
  says 'NO SE PUDO REVISAR' 'Acceso total al disco'
}

test_check_writes_nothing() {
  prepare
  local before
  photo() { (cd "$T" && find . -exec stat -f '%N %p %z %m %c' {} + | sort); }
  script curl 'exit 7'
  before=$(photo)
  guard --check
  exits 0
  [[ $(photo) == $before ]]
  is_gone "$DATA"

  watch 1
  print 'alias a=b' >> ~/.zshrc
  mkdir ~/.n2
  chmod 755 "$DATA"
  before=$(photo)
  guard --check
  exits 1
  says 'Cambió ~/.zshrc'
  [[ $(photo) == $before ]]
}

test_check_shows_what_was_reviewed_and_hides_secrets() {
  prepare
  print -r -- 'export NPM_TOKEN=abc123; node /tmp/x &!' >> ~/.zshrc
  watch 1
  review_all
  guard --check
  exits 1
  says 'NPM_TOKEN=<oculto>' 'node /tmp/x &!'
  [[ $OUT != *abc123* ]]
}

test_fix_wakes_the_notification_center() {
  prepare
  # Hijo de otro programa: zsh no deja de dar vueltas si se detiene uno suyo. Y se detiene cuando ese
  # programa ya salió, porque al salir macOS despierta a los que deja detenidos.
  local pid=$(/bin/sh -c 'sleep 20 > /dev/null 2>&1 & echo $!')
  is_adopted() { (( $(/bin/ps -o ppid= -p $pid) == 1 )); }
  is_stopped() { [[ $(/bin/ps -o stat= -p $pid) == T* ]]; }
  wait_until 5 is_adopted
  kill -STOP $pid
  wait_until 5 is_stopped
  : > "$T/processes"
  process $pid T NotificationCent /System/Library/CoreServices/NotificationCenter.app/Contents/MacOS/NotificationCenter
  guard --check
  exits 1
  is_stopped
  guard --fix
  exits 1
  says 'volvió a funcionar'
  not is_stopped
  kill $pid
}

# --- La vigilancia ---

test_setup_state_without_baseline() {
  prepare
  watch 1
  state_is setup
  baseline ''
  watch 1
  state_is ok
}

test_alert_in_setup_is_alert() {
  prepare
  mkdir ~/.n2
  watch 1
  state_is alert
}

test_watch_serves_requests() {
  prepare
  start_watch TICK=100
  mkdir ~/.n2
  sleep 5  # los pedidos esperan un poco después de una revisión completa
  guard --request check
  exits 0
  wait_until 3 is_gone "$DATA/request-check"
  wait_until 10 pending campaign_file
  stop_watch
}

# Las demás pruebas los cambian, y con uno mal escrito nadie notaría que la vigilancia mira tarde.
test_real_times() {
  prepare
  override 'print "$QUICK_EVERY $FULL_EVERY $REST $ANSWER_LIMIT $TICK $ROUNDS"' exit
  guard --version
  [[ $OUT == '10 300 5 60 100 0' ]] || { print -r -- "Los tiempos: $OUT"; return 1; }
}

test_full_check_comes_back() {
  prepare
  watch 8 FULL_EVERY=3
  full_checks_were 3
}

test_quick_round_sees_network_processes_and_startup_files() {
  prepare
  start_watch QUICK_EVERY=2
  mkdir ~/.n2
  connection node 300 104.21.85.56:443
  cp ~/.zshrc "$T/zshrc"
  print 'node /tmp/x &!' >> ~/.zshrc
  wait_until 10 pending c2_connection
  wait_until 10 pending rc_suspicious_line
  pending rc_changed
  cp "$T/zshrc" ~/.zshrc
  wait_until 10 eval '[[ $(entry rc_suspicious_line state) == resolved ]]'
  not pending campaign_file
  full_checks_were 1
  stop_watch
}

# permission_is RESPUESTA: lo que guarda la vigilancia después de una vuelta.
permission_is() {
  watch 1
  [[ $(<"$DATA/status.json") == *"\"fda\": $1,"* ]] && return
  print -r -- "No dice $1: $(<"$DATA/status.json")"
  return 1
}

# macOS guarda los permisos en dos listas, y en la 27.3 la de la persona no existe. Solo cuenta si falta la del sistema.
test_permission_is_recorded() {
  prepare
  local list=com.apple.TCC/TCC.db
  local system="$T/root/Library/Application Support/$list" own="$HOME/Library/Application Support/$list"
  mkdir -p "${system:h}" "${own:h}"
  permission_is null
  print x > "$own"
  permission_is true
  chmod 000 "$own"
  permission_is false
  print x > "$system"
  permission_is true
  chmod 000 "$system"
  chmod 600 "$own"
  permission_is false
  rm "$own"
  permission_is false
  chmod 600 "$system"
  permission_is true
}

# Lo que se sabía antes no cuenta, y no poder mirar no es lo mismo que no tener el permiso.
test_permission_that_cannot_be_known_is_not_recorded() {
  prepare
  local list=com.apple.TCC/TCC.db
  local system="$T/root/Library/Application Support/$list" own="$HOME/Library/Application Support/$list"
  mkdir -p "${system:h}" "${own:h}"
  print x > "$own"
  permission_is true
  ln -s TCC.db "$system"  # existe, y no se puede abrir por otra razón
  permission_is null
  rm "$system"
  local odd
  for odd in 'mkdir "$system"' 'mkfifo "$system"' 'ln -s "$own" "$system"'; do  # otra cosa en su lugar se abre sin permiso
    eval $odd
    permission_is null
    rm -d "$system"
  done
  permission_is true
  rm "$own"
  permission_is null
}

test_failed_checks_do_not_stop_the_others() {
  prepare
  touch "$T/root/tmp/0123abcdflag"
  watch 1
  baseline ''
  pending rat_lock_file
  rm "$T/root/tmp/0123abcdflag"
  mkdir ~/.n2
  # El segundo es un error que termina cualquier programa de zsh.
  override TICK=1 QUICK_EVERY=1 ROUNDS=2 'check_files() { return 1; }' 'check_hosts_block() { : $(( 1 / 0 )); }' \
    'check_network() { no_existe; }'
  watch_command
  pending rat_lock_file  # lo que no se pudo mirar no se da por resuelto
  pending campaign_file
  logged 'check_files'
  logged 'check_hosts_block'
  logged 'check_network'
  rmdir ~/.n2
  review_all
  watch_command
  state_is change
  [[ $(<"$DATA/status.json") == *'quedó incompleta'* ]]
  watch 1
  state_is ok
}

test_change_is_not_lost_if_it_could_not_be_recorded() {
  prepare
  watch 1
  print 'alias a=b' >> ~/.zshrc
  ln -sf "$T/victim" "$DATA/reviewed.json"
  watch 2
  rc_changed
  rm "$DATA/reviewed.json"
  watch 1
  pending rc_changed
  not rc_changed
  review_all
  watch 2
  not pending rc_changed
}

# Lo que preparó una revisión que no se registró no puede quedar como conocido por otra que falló.
test_failed_startup_check_commits_nothing() {
  prepare
  watch 1
  print 'alias a=b' >> ~/.zshrc
  "$PYTHON" -I -B "$LIB/rcfiles.py" check --home "$HOME" --data "$DATA" > /dev/null
  watch 1 'check_shell_files() { return 1; }'
  rc_changed
}

# Cualquier programa puede escribir las copias. Compararlas no puede dejar sin avisar de lo demás.
test_hostile_copies_do_not_stop_the_watch() {
  prepare
  watch 1
  mkdir ~/.n2
  printf '%40snode /x\n' '' >> ~/.zshrc
  "$PYTHON" -I -B -c '
import json, sys
sys.path.insert(0, sys.argv[1])
import rcfiles
data = sys.argv[2]
index = json.load(open(f"{data}/rc-index.json"))
for number in range(100):
    path = f"{rcfiles.FISH_FOLDER}/{number}.fish"
    index[path] = ["0" * 64, None]
    open(f"{data}/{rcfiles.copy_name(path)}", "w").write("\\\"" * 16000)
json.dump(index, open(f"{data}/rc-index.json", "w"))' "$LIB" "$DATA"
  watch 1
  pending campaign_file
  pending rc_suspicious_line
  pending rc_copies_lost
  [[ $(<"$DATA/status.json") == *'"incomplete": false'* ]]
}

test_hostile_link_target_does_not_stop_the_watch() {
  prepare
  mkdir -p ~/.config/fish/conf.d
  ln -s ~/nada ~/.config/fish/conf.d/x.fish
  watch 1
  mkdir ~/.n2
  printf '%40snode /x\n' '' >> ~/.zshrc
  "$PYTHON" -I -B -c '
import json, sys
index = json.load(open(sys.argv[1]))
index[".config/fish/conf.d/x.fish"][1] = "\x7f" * 5000
json.dump(index, open(sys.argv[1], "w"))' "$DATA/rc-index.json"
  watch 1
  pending campaign_file
  pending rc_suspicious_line
  pending rc_copies_lost
  not pending rc_changed
  [[ $(<"$DATA/status.json") == *'"incomplete": false'* ]]
}

test_comparison_that_does_not_end_loses_no_alert() {
  prepare
  watch 1
  mkdir ~/.n2
  printf '%40snode /x\n' '' >> ~/.zshrc
  cp -R "$LIB" "$T/lib"
  sed -i '' -e 's/^MAX_SECONDS = 30.*/MAX_SECONDS = 1/' \
    -e 's/^if __name__ == .*/describe = lambda *_: re.match("(a+)+b", "a" * 64)\n&/' "$T/lib/rcfiles.py"
  watch 1 "LIB='$T/lib'"
  pending campaign_file
  pending rc_suspicious_line
  logged 'No terminó «check_shell_files»'
  [[ $(<"$DATA/status.json") == *'"incomplete": true'* ]]
  not pending rc_changed
  watch 1  # el cambio no se perdió
  pending rc_changed
  [[ $(<"$DATA/status.json") == *'"incomplete": false'* ]]
}

# Las Command Line Tools se actualizan mientras la vigilancia corre, y el Python de antes ya no está.
test_watch_looks_for_python_again() {
  prepare
  watch 1 PYTHON=/no/existe
  [[ ! -e $DATA/status.json ]]
  watch 2 PYTHON=/no/existe "choose_python() { (( round < 2 )) || PYTHON='$PYTHON'; }"
  [[ -s $DATA/status.json ]]  # volvió a guardar lo que revisa
}

# --- Pedidos ---

test_request_that_cannot_be_removed_is_served_once() {
  prepare
  mkdir -p "$DATA/request-check"
  print -r -- '#!/bin/sh
echo "$*" >> "'$T'/python"
exec "'$PYTHON'" "$@"' > "$T/bin/contador"
  chmod +x "$T/bin/contador"
  watch 6 "PYTHON='$T/bin/contador'"
  full_checks_were 2
  (( $(grep -c 'store.py.*remove' "$T/python") == 1 ))
  rmdir "$DATA/request-check"
  local kind
  for kind in "ln -s /no/existe" "ln -s $HOME" mkfifo; do
    rm "$T/fulls"
    ${=kind} "$DATA/request-check"
    watch 6
    rm "$DATA/request-check"
    # Un enlace se puede atender, pero nunca borrar ni seguir.
    full_checks_were 2
  done
}

test_requests_one_after_another_leave_a_pause() {
  prepare
  # En cada segundo que espera, alguien vuelve a pedir una revisión.
  watch 4 REST=5 "wait_a_second() { echo x >> '$T/seconds'; touch '$DATA/request-check'; }"
  full_checks_were 4
  (( $(wc -l < "$T/seconds") == 3 * 5 ))
}

# Guardarla no marca nada como revisado: un cambio visto justo antes desaparecería sin que nadie lo lea.
test_baseline_request_saves_what_is_there() {
  prepare
  watch 1
  print 'alias a=b' >> ~/.zshrc
  launch_item ~/Library/LaunchAgents/com.example.plist /usr/bin/true
  watch 1
  pending rc_changed
  guard --request baseline
  exits 0
  watch 2
  is_gone "$DATA/request-baseline"
  grep -qxF 'LA ~/Library/LaunchAgents/com.example.plist' "$DATA/baseline.txt"
  not grep -qxF 'MARK browsers' "$DATA/baseline.txt"
  pending rc_changed
  guard --ack
  watch 1
  state_is ok
}

# Un cambio entre la revisión y la línea base se informa en la siguiente.
test_change_while_the_baseline_is_saved_is_not_lost() {
  prepare
  watch 1
  guard --request baseline
  watch 2 "system_baseline() { print x; print 'alias a=b' >> ~/.zshrc; }"
  [[ -f $DATA/baseline.txt ]]
  watch 1
  pending rc_changed
}

# refused MOTIVO [CÓDIGO…]: se pide la línea base, no se guarda y el registro dice por qué.
refused() {
  guard --request baseline
  watch 2 "${@[2,-1]}"
  is_gone "$DATA/request-baseline"
  is_gone "$DATA/baseline.txt"
  logged "No se guardó porque $1"
}

test_baseline_is_refused_with_an_alert() {
  prepare
  mkdir ~/.n2
  refused 'hay una alerta'
  state_is alert
  review_all  # marcarla como revisada no la quita
  rm "$DATA/events.jsonl"
  refused 'hay una alerta'
  rmdir ~/.n2
  guard --request baseline
  watch 2
  [[ -f $DATA/baseline.txt ]]
}

test_baseline_is_refused_with_a_warning_not_accepted() {
  prepare
  proxy 10.0.0.1
  refused 'falta aceptar un aviso'
  guard --accept $(entry proxy_configured key)
  guard --request baseline
  watch 2
  [[ -f $DATA/baseline.txt ]]
}

test_baseline_is_refused_if_something_was_not_seen() {
  prepare
  local failure
  for failure in 'check_files() { return 1; }' 'check_shell_files() { return 1; }'; do
    rm -rf "$DATA"
    guard --request baseline
    override TICK=1 QUICK_EVERY=1 REST=1 ROUNDS=2 "$failure"
    watch_command
    is_gone "$DATA/baseline.txt"
    logged 'No se guardó porque algo no se pudo revisar'
  done
  rm -rf "$DATA"
  watch_browsers
  guard --request baseline
  override TICK=1 QUICK_EVERY=1 REST=1 ROUNDS=2 'check_browsers() { : $(( 1 / 0 )); }'
  watch_command
  is_gone "$DATA/baseline.txt"
  logged 'No se guardó porque algo no se pudo revisar'
  rm -rf "$DATA"
  chmod 000 ~/.npmrc
  refused 'algo no se pudo revisar'
}

# Si se guardara sin las copias de los archivos de inicio, después parecería que alguien las borró.
test_refused_baseline_leaves_no_false_notice() {
  prepare
  guard --request baseline
  watch 2 'check_shell_files() { return 1; }'
  watch 1
  not pending rc_copies_lost
  state_is setup
}

test_baseline_is_refused_if_it_cannot_be_saved() {
  prepare
  refused 'algo de lo que se guarda en ella no se pudo leer' 'system_baseline() { print a; return 1; }'
  ln -sf "$T/victim" "$DATA/reviewed.json"  # así la revisión no se registra completa
  refused 'no se pudo guardar o leer el resultado de la revisión'
  rm "$DATA/reviewed.json"
  refused 'es demasiado grande' "system_baseline() { print -r -- \${(l:1100000::x:)}; }"
  refused 'no se pudo escribir' 'store() { [[ $1 == remove ]] && rm "$DATA/$2"; }'
}

# Lo que pasa a la línea base no se vuelve a encontrar, y sigue ahí. Quien instala a mano no lo acepta: lo marca en la ventana.
test_what_goes_into_the_baseline_is_not_gone() {
  prepare
  trusted_cert 'mkcert ana@mac'
  watch 1
  review_all
  guard --request baseline
  watch 2
  [[ -f $DATA/baseline.txt ]]
  watch 1
  logged 'Ya no se avisa, porque lo aceptaste: Esta Mac confía en un certificado'

  print -r -- 'Wi-Fi|6.6.6.6' > "$T/services"  # una alerta que pasa a la línea base más tarde
  watch 1
  pending network_changed
  review_all
  guard --request baseline
  watch 2
  watch 1
  logged 'Ya no se avisa, porque lo aceptaste: Cambió la configuración de red'
  not logged 'Ya no está'

  # Una revisión que no la puede leer encuentra otra vez el certificado: no es nuevo, y después tampoco se fue.
  local count=$(grep -c 'Esta Mac confía' "$DATA/events.jsonl")
  chmod 0 "$DATA/baseline.txt"
  watch 1
  logged 'leer la línea base'
  chmod 600 "$DATA/baseline.txt"
  watch 1
  [[ $(grep -c 'Esta Mac confía' "$DATA/events.jsonl") == $count ]]
}

test_baseline_that_was_not_saved_hides_nothing() {
  prepare
  trusted_cert 'mkcert ana@mac'
  watch 1
  review_all
  local before=$(<"$DATA/open.json")
  refused 'no se pudo escribir' 'store() { [[ $1 == remove ]] && rm "$DATA/$2"; }'
  [[ $(<"$DATA/open.json") == "$before" ]]
  rm "$T/certs"
  watch 1
  logged 'Ya no está: Esta Mac confía en un certificado'
  not logged 'Ya no se avisa'
}

test_baseline_is_saved_even_if_what_it_hides_cannot_be_marked() {
  prepare
  trusted_cert 'mkcert ana@mac'
  watch 1
  review_all
  guard --request baseline
  watch 2 'functions[real_events]=$functions[events]' \
    "events() { [[ \$1 != baseline-saved ]] || { : > '$T/asked'; return 3 }; real_events \"\$@\"; }"
  [[ -f $T/asked && -f $DATA/baseline.txt ]]
  watch 1
  logged 'Ya no está: Esta Mac confía en un certificado'
  not logged 'No se guardó la línea base'
}

test_baseline_that_crashes_does_not_stop_the_watch() {
  prepare
  guard --request baseline
  override TICK=1 QUICK_EVERY=1 REST=1 ROUNDS=3 'system_baseline() { : $(( 1 / 0 )); }'
  watch_command
  is_gone "$DATA/baseline.txt"
  logged 'No se guardó la línea base'
}

# La primera vez que se enciende con permiso se toma la línea base de navegadores, una sola vez, y lo que ya estaba no es
# nuevo. Apagada nunca se toma.
test_browser_baseline_is_taken_once_when_enabled_with_permission() {
  prepare
  guard --request baseline
  watch 2
  [[ -f $DATA/baseline.txt ]]
  not grep -qxF 'MARK browsers' "$DATA/baseline.txt"
  native_host "$SUPPORT/Google/Chrome" com.example.app /Applications/X.app/host
  extension 1
  mkdir -p "$DATA"
  print on > "$DATA/browser-watch"
  watch 1
  not grep -qxF 'MARK browsers' "$DATA/baseline.txt"
  mkdir -p "$HOME/Library/Application Support/com.apple.TCC"
  print x > "$HOME/Library/Application Support/com.apple.TCC/TCC.db"
  watch 1
  grep -qxF 'MARK browsers' "$DATA/baseline.txt"
  grep -q '^NMH ' "$DATA/baseline.txt"
  not pending new_native_host
  not pending new_profile
  not pending new_extension
  local before=$(<"$DATA/baseline.txt") count=$(grep -c '^MARK browsers$' "$DATA/baseline.txt")
  watch 1
  [[ $(<"$DATA/baseline.txt") == $before && $count == 1 ]]
}

# Apagar no cierra ni borra un hallazgo real de navegador que ya estaba abierto.
test_turning_off_browser_watch_keeps_real_browser_alerts() {
  prepare
  watch_browsers
  extension 4
  watch 1
  pending unpacked_extension
  state_is alert
  print off > "$DATA/browser-watch"
  watch 1
  pending unpacked_extension
  [[ $(entry unpacked_extension state) == open ]]
  state_is alert
}

# --- Terminar la instalación ---

# Cada prueba espera un solo pedido: una revisión completa tarda unos 2 s y la vigilancia vive 60.

test_finish_install_with_an_alert() {
  prepare
  mkdir ~/.n2
  start_watch QUICK_EVERY=2 REST=1
  guard --finish-install
  exits 3
  says --pending
  one_line
  is_gone "$DATA/baseline.txt"
  stop_watch
}

test_finish_install_with_a_reviewed_alert() {
  prepare
  mkdir ~/.n2
  start_watch QUICK_EVERY=2 REST=1
  review_all  # eso no la quita
  not pending campaign_file
  guard --finish-install
  exits 3
  says 'en el registro'
  one_line
  is_gone "$DATA/baseline.txt"
  stop_watch
}

# En la Mac de una empresa la política sigue ahí. Marcarla es lo único que la persona puede hacer.
test_finish_install_with_a_reviewed_alert_that_is_yours() {
  prepare
  mkdir -p "$SYS/Library/Managed Preferences"
  print -r -- '<plist version="1.0"><dict><key>ExtensionInstallForcelist</key><array><string>aaaabbbbccccddddeeeeffffgggghhhh</string></array></dict></plist>' \
    > "$SYS/Library/Managed Preferences/com.google.Chrome.plist"
  mkdir -p ~/"Library/Application Support/Google/Chrome/Default"
  watch_browsers
  start_watch QUICK_EVERY=2 REST=1 \
    'check_browsers() { "$PYTHON" -I -B "$LIB/browsers.py" check --home "$HOME" --sys "$SYS" | read_findings; }'
  pending forced_policy
  guard --finish-install
  exits 3
  is_gone "$DATA/baseline.txt"
  review_all  # lo que hace la persona en el registro
  guard --finish-install
  exits 0
  one_line
  [[ -f $DATA/baseline.txt && $(<"$DATA/open.json") == *forced_policy* ]]
  stop_watch
}

# Desconectar la Mac es el primer paso ante una alerta, y termina su conexión.
test_finish_install_with_an_alert_that_ended() {
  prepare
  connection node 300 104.21.85.56:443
  start_watch QUICK_EVERY=2 REST=1
  pending c2_connection
  : > "$T/connections"
  connection rapportd 100 140.82.112.3:443
  guard --finish-install
  exits 3
  says 'Ya no se ve' 'la persona'
  one_line
  is_gone "$DATA/baseline.txt"
  [[ $(entry c2_connection state) == resolved ]]
  review_all  # lo que hace la persona en el registro
  guard --finish-install
  exits 0
  [[ -f $DATA/baseline.txt ]]
  stop_watch
}

test_finish_install_with_a_warning() {
  prepare
  proxy 10.0.0.1
  start_watch QUICK_EVERY=2 REST=1
  guard --finish-install
  exits 4
  says --accept 'Ver qué falta…'
  one_line
  is_gone "$DATA/baseline.txt"
  stop_watch
}

# Al actualizar ya hay línea base, y «Ver qué falta…» no sale en el menú.
test_finish_install_with_a_warning_after_the_first_time() {
  prepare
  start_watch QUICK_EVERY=2 REST=1
  guard --finish-install
  exits 0
  launch_item ~/Library/LaunchAgents/a.plist /usr/bin/true
  guard --finish-install
  exits 4
  says --accept '«Abrir mac-code-guard…»' '«Registro»'
  [[ $OUT != *'Ver qué falta'* ]]
  one_line
  stop_watch
}

test_finish_install_with_an_accepted_warning() {
  prepare
  proxy 10.0.0.1
  start_watch QUICK_EVERY=2 REST=1
  guard --accept $(entry proxy_configured key) $(entry proxy_configured digest)
  exits 0
  state_is setup
  guard --finish-install
  exits 0
  one_line
  [[ -f $DATA/baseline.txt ]]
  stop_watch
}

test_finish_install_that_cannot_be_sure() {
  prepare
  override TICK=1 ANSWER_LIMIT=1
  guard --finish-install  # nadie contesta
  exits 5
  says 'MacCodeGuard esté abierta'
  one_line
  is_gone "$DATA/baseline.txt"
  chmod 000 ~/.npmrc
  start_watch QUICK_EVERY=2 REST=1
  guard --finish-install
  exits 5
  says 'algo no se pudo revisar. El registro dice qué y por qué'
  [[ $OUT != *'Acceso total al disco'* ]]  # el permiso ya no es requisito de la instalación
  one_line
  is_gone "$DATA/baseline.txt"
  stop_watch
}

# Si nadie tiene los puertos del acceso remoto, no hace falta una red para saber que está apagado.
test_finish_install_without_network() {
  prepare
  network
  start_watch QUICK_EVERY=2 REST=1
  guard --finish-install
  exits 0
  one_line
  [[ -f $DATA/baseline.txt ]]
  stop_watch
}

# Si alguien los tiene, no se sabe. El registro dice por qué, y se resuelve solo cuando la Mac vuelve a tener red.
test_finish_install_without_network_and_with_a_port_in_use() {
  prepare
  in_use
  network
  start_watch $IN_USE QUICK_EVERY=2 REST=1
  guard --finish-install
  exits 5
  says 'algo no se pudo revisar. El registro dice qué y por qué'
  [[ $OUT != *'Casi siempre'* && $OUT != *'permiso'* ]]  # el permiso no es la causa
  one_line
  is_gone "$DATA/baseline.txt"
  logged 'la Mac no está en ninguna red'
  not logged 'macOS no lo permite'
  not logged 'falla de mac-code-guard'
  network ::ffff:127.0.0.1
  guard --finish-install
  exits 4  # ahora se sabe: está encendido
  pending remote_access
  kill $SERVER
  stop_watch
}

# Sin la opción, o sin el permiso necesario, la instalación termina y la línea base queda sin navegadores.
test_finish_install_without_permission_or_browser_watch() {
  prepare
  start_watch QUICK_EVERY=2 REST=1
  guard --finish-install
  exits 0
  one_line
  [[ -f $DATA/baseline.txt ]]
  not grep -qxF 'MARK browsers' "$DATA/baseline.txt"
  not grep -q '^NMH ' "$DATA/baseline.txt"
  stop_watch
}

test_finish_install_with_browser_watch_on_and_without_permission() {
  prepare
  mkdir -p "$DATA"
  print on > "$DATA/browser-watch"
  start_watch QUICK_EVERY=2 REST=1
  guard --finish-install
  exits 0
  one_line
  [[ -f $DATA/baseline.txt ]]
  not grep -qxF 'MARK browsers' "$DATA/baseline.txt"
  not grep -q '^NMH ' "$DATA/baseline.txt"
  stop_watch
}

# El ícono dice que faltó algo, y no «Todo limpio».
test_state_without_network_and_with_a_port_in_use() {
  prepare
  watch 1
  baseline ''
  in_use
  network
  watch 1 $IN_USE
  state_is change
  [[ $(<"$DATA/status.json") == *'Una revisión quedó incompleta'* ]]
  kill $SERVER
  watch 1
  state_is ok
  [[ $(<"$DATA/status.json") == *'Todo limpio'* ]]
}

# Con una variable así en la Terminal, zsh no pone su reloj, y sin él las esperas no terminan nunca.
test_finish_install_ends_whatever_the_terminal_exports() {
  prepare
  override TICK=1 ANSWER_LIMIT=1
  local name
  for name in EPOCHREALTIME EPOCHSECONDS epochtime; do
    CODE=0
    OUT=$(HOME="$T/home" MACGUARD_TEST_ROOT="$T" /usr/bin/env $name=5 /usr/bin/perl -e 'alarm 10; exec @ARGV' \
      /bin/zsh -f "$REPO/src/mac-code-guard.zsh" --finish-install 2>&1) || CODE=$?
    exits 5
    says 'No se pudo comprobar: la vigilancia no terminó una revisión'
    one_line
  done
}

# Una línea base vieja no puede pasar por la que se acaba de pedir.
test_finish_install_does_not_trust_an_old_baseline() {
  prepare
  baseline vieja
  start_watch QUICK_EVERY=2 REST=1 ANSWER_LIMIT=6 'system_baseline() { return 1; }'
  guard --finish-install
  exits 5
  one_line
  stop_watch
}

# Entre la revisión y la línea base puede aparecer algo. No puede decir «Listo» ni esperar en vano.
finish_install_stops_with() {
  prepare
  baseline vieja
  start_watch QUICK_EVERY=1 REST=1 'check_network_config() { :; }' "system_baseline() { $2; return 1; }"
  guard --finish-install
  exits $1
  one_line
  not says 'no guardó la línea base' > /dev/null
  stop_watch
}
test_finish_install_is_not_done_if_the_state_cannot_be_read() {
  prepare
  # --finish-install solo lee bien la primera respuesta; la vigilancia, que pregunta con 0, siempre.
  # El límite corto empieza cuando ya está la línea base: con la Mac ocupada, la vigilancia tarda en guardarla.
  start_watch QUICK_EVERY=2 REST=1 'functions[real_wait]=$functions[wait_a_second]' "wait_a_second() {
    real_wait
    [[ ! -f '$DATA/baseline.txt' ]] || (( deadline < EPOCHREALTIME + 2 )) || deadline=\$(( EPOCHREALTIME + 2 ))
  }" 'functions[real_events]=$functions[events]' "events() {
    [[ \$1 == verdict && \$2 != 0 ]] || { real_events \"\$@\"; return }
    [[ ! -e '$T/seen' ]] || return 1
    local word=\$(real_events \"\$@\")
    [[ \$word != clean ]] || : > '$T/seen'
    print -r -- \"\$word\"
  }"
  guard --finish-install
  [[ -f $DATA/baseline.txt ]]
  exits 5
  one_line
  stop_watch
}
test_finish_install_stops_with_a_new_alert() { finish_install_stops_with 3 "print 'node /tmp/x &!' >> ~/.zshrc"; }
test_finish_install_stops_with_a_new_warning() { finish_install_stops_with 4 'repeat 31 print >> ~/.zshrc'; }
test_finish_install_stops_with_something_not_seen() { finish_install_stops_with 5 'chmod 000 ~/.zshrc'; }

# --- Las demás opciones ---

test_accept_ack_and_pending() {
  prepare
  proxy 10.0.0.1
  mkdir ~/.n2
  watch 1
  local key=$(entry proxy_configured key) digest=$(entry proxy_configured digest)
  guard --accept $key otro
  exits 1
  says --pending
  guard --accept no-existe
  exits 1
  guard --accept $(entry campaign_file key)
  exits 3
  says 'una alerta'
  pending proxy_configured
  guard --accept $key $digest
  exits 0
  not pending proxy_configured
  logged 'Aceptado al instalar'

  print 'alias a=b' >> ~/.zshrc
  watch 1
  pending rc_changed
  guard --ack
  exits 0
  not pending rc_changed
  pending campaign_file
  print -n '{' > "$DATA/open.json"
  guard --ack
  exits 3
  says 'No se pudo'
  guard --pending
  exits 3
}

test_alert_that_ends_waits_for_a_person() {
  prepare
  watch_browsers
  guard --request baseline
  watch 2
  connection node 300 104.21.85.56:443
  process 300 S 'Google Chrome' '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome --remote-debugging-port=9222'
  print -r -- 'Wi-Fi|6.6.6.6' > "$T/services"
  watch 1
  : > "$T/connections"
  connection rapportd 100 140.82.112.3:443
  sed -i '' /remote-debugging-port/d "$T/processes"
  print -r -- 'Wi-Fi|' > "$T/services"
  watch 1
  watch 1  # una revisión limpia más tampoco las quita
  local code
  for code in c2_connection real_profile_debug network_changed; do
    [[ $(entry $code state) == resolved && $(entry $code title) == 'Ya no se ve, y nadie la revisó: '* ]]
  done
  state_is alert
  review_all
  watch 1
  [[ $(run_guard --pending) == '[]' ]]
  state_is ok
}

test_test_alert_until_the_next_full_check() {
  prepare
  proxy 10.0.0.1
  watch 1
  guard --test-alert
  exits 0
  state_is alert
  [[ $(entry test section) == 0 ]]
  pending proxy_configured  # la prueba no revisó nada, así que no cierra lo demás
  watch 1
  not pending test
  state_is setup
}

test_show_icon_leaves_a_request_for_the_app() {
  prepare
  guard --show-icon
  exits 0
  [[ -f $DATA/request-show-icon ]]
  watch 2
  [[ -f $DATA/request-show-icon ]]
}

test_requests_that_cannot_be_written() {
  prepare
  print x > "$DATA"
  local option
  for option in '--request check' '--request baseline' --show-icon --test-alert --ack; do
    guard ${=option}
    exits 3
    says 'No se pudo'
  done
  override TICK=1 ANSWER_LIMIT=1
  guard --finish-install
  exits 5
}

test_version_help_and_wrong_usage() {
  prepare
  guard --version
  exits 0
  [[ $OUT == "$(<"$REPO/VERSION")" ]]
  guard --help
  exits 0
  says --check --fix --request --pending --accept --ack --finish-install --test-alert --show-icon --version
  local args
  for args in --nada '--check x' --request '--request nada' '--request check x' --accept '--accept a b c' '--ack x' \
              '--watch 5' '--help x'; do
    guard ${=args}
    exits 2
    says --help
  done
  is_gone "$DATA"
}

# version_with_commit CARPETA: lo que dice --version según el COMMIT que hay en CARPETA, que tiene el VERSION. Uno dañado es no
# saberlo, y nada de lo que tiene se muestra.
version_with_commit() {
  local file=$1/COMMIT version=$(<"$1/VERSION") commit=3fa9c1d0e2b4a6978877665544332211ffeeddcc damaged
  # version_is TEXTO
  version_is() {
    guard --version
    exits 0
    [[ $OUT == "$1" ]] || { print -r -- "Con: ${damaged-}"$'\n'"Hay: $OUT"$'\n'"Se esperaba: $1"; return 1; }
  }
  print -r -- $commit > "$file"
  version_is "$version (3fa9c1d)"
  print -r -- $commit-dirty > "$file"
  version_is "$version (3fa9c1d, con cambios)"
  for damaged in 'print ${commit}a' 'print ${commit%?}' 'print ${(U)commit}' 'print $commit-otra' 'print -l $commit $commit' \
    'print -n $commit' 'print $commit"\n"' 'print $commit"\0"' 'print "\e[2J$commit"' 'print hola' 'print -n' \
    'print -r -- ${(l:100000::a:)}'; do
    eval "$damaged" > "$file"
    version_is "$version"
  done
  chmod 000 "$file"
  version_is "$version"
  for damaged in 'mkdir "$file"' 'mkfifo "$file"' 'ln -s /no/existe "$file"'; do
    rm -f "$file"
    eval "$damaged"
    version_is "$version"
    rm -d "$file"
  done
}

test_installed_copy_finds_its_version() {
  prepare
  mkdir "$T/instalado"
  cp -R "$REPO/src/" "$REPO/VERSION" "$T/instalado"
  REPO=$T/otro
  mkdir "$REPO"
  mv "$T/instalado" "$REPO/src"
  guard --version
  [[ $OUT == "$(<"$REPO/src/VERSION")" ]]
  version_with_commit "$REPO/src"
  rm "$REPO/src/lib/checks.zsh"
  guard --check
  exits 5
  says 'Vuelve a instalar'
}

test_no_forbidden_commands() {
  prepare
  local name
  for name in git ssh brew npm osascript node pnpm bun; do
    script $name "touch '$T/prohibido-$name'"
  done
  : > "$T/processes"
  process 300 S 'Google Chrome' "/Applications/Google Chrome --remote-debugging-port=1"
  print 'alias a=b' >> ~/.zshrc
  guard --request baseline
  watch 3
  guard --check
  [[ -z $(print -r -- "$T"/prohibido-*(N)) ]]
}

# --- shell.zsh ---

test_shell_file() {
  prepare
  local folder="$T/l'été dev"
  mkdir "$folder"
  cp "$REPO/src/shell.zsh" "$folder"
  print -r -- 'print -r -- "$FOO|$HOME|$1|$2"' > "$folder/mac-code-guard.zsh"
  # Sin npm-guard no falla, y el comando corre sin las variables de la Terminal.
  [[ $(FOO=x /bin/zsh -fc 'source "$1" && mac-code-guard --check "a b"' - "$folder/shell.zsh" 2>&1) == "|$HOME|--check|a b" ]]
  [[ $(FOO=x /bin/zsh -fc 'source "$1" && mcg --check "a b"' - "$folder/shell.zsh" 2>&1) == "|$HOME|--check|a b" ]]
  mkdir "$folder/npm-guard"
  print -r -- $'print cargado\n_npm_guard_folder=x\n_npm_guard_order() { print -r -- "orden:$@" }' \
    > "$folder/npm-guard/npm-guard.zsh"
  [[ $(FOO=x /bin/zsh -fc 'source "$1"' - "$folder/shell.zsh" 2>&1) == cargado ]]
  [[ $(/bin/zsh -fc 'source "$1" && mcg npm-guard estado "a b"' - "$folder/shell.zsh" 2>&1) == $'cargado\norden:npm-guard estado a b' ]]
  [[ $(/bin/zsh -fc 'source "$1" && mac-code-guard npm-guard revisar x' - "$folder/shell.zsh" 2>&1) == $'cargado\norden:npm-guard revisar x' ]]
  [[ $(/bin/zsh -fc 'source "$1"; print ${+functions[npm-guard]}' - "$folder/shell.zsh" 2>&1) == $'cargado\n0' ]]
}
