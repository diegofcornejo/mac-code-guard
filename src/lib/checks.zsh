# Las revisiones, por sección. Necesita common.zsh e indicators.zsh.
#
# Cada check_* agrega sus hallazgos a FINDINGS, así que nunca se llama dentro de $(…).
# Si no pudo mirar algo lo dice con `blocked`: callar sería decir que está limpio.

# --- Qué revisar en cada vuelta ---

BROWSER_WATCH=off  # on si la persona eligió vigilar su navegador; lo lee browser_watch_on en cada vuelta
BASELINE_MARK='MARK browsers'  # la línea que browsers.py pone en la línea base cuando revisa navegadores

# browser_watch_on: lee la opción de la persona, sin cargarla, y la deja en BROWSER_WATCH: on u off. Como
# browser_watch.py, solo un archivo normal que dice «on» con su salto de línea está encendido, y nunca se sigue un enlace.
browser_watch_on() {
  local file=$DATA/browser-watch
  BROWSER_WATCH=off
  [[ -f $file && ! -L $file ]] || return 0
  read_start "$file" 5 || return 0  # uno de verdad dice «on\n» u «off\n»: no hay por qué leer más
  if [[ $REPLY == $'on\n' ]]; then BROWSER_WATCH=on; fi
  return 0
}

# browser_checks_on: si hay que revisar los navegadores en esta vuelta: la opción está encendida y la vigilancia tiene
# Acceso total al disco. Sin el permiso no se revisan: saldría `blocked` en vez de lo que hay, y no es un error de la
# instalación. Deja el permiso en REPLY: 1, 0 o unknown.
browser_checks_on() {
  [[ $BROWSER_WATCH == on ]] || return 1
  full_disk_access
  [[ $REPLY == 1 ]]
}

# survive ORDEN…: la corre y dice si terminó bien. Un error grave de zsh no termina la vigilancia.
survive() {
  local failed=1
  { "$@" && failed=0; } always { TRY_BLOCK_ERROR=0; }
  return failed
}

# run_check SECCIONES REVISIÓN…: si falla, esas secciones cuentan como no revisadas y las demás siguen.
run_check() {
  local -a sections=(${(s:,:)1})
  shift
  survive "$@" && return
  BLOCKED+=($sections)
  finding info $sections[1] check_failed $1 'Una revisión falló' \
    "No terminó «$1», así que no se sabe si ahí hay algo nuevo. Lo que ya estaba abierto sigue abierto." \
    "$IF_REPEATED"
  return 1
}

# quick_checks [--no-save]
quick_checks() {
  run_check 1 check_network
  run_check 2 check_processes
  ! browser_checks_on || run_check 2 check_browser_flags
  SHELL_FILES_READY=0
  ! run_check 4 check_shell_files "$@" || SHELL_FILES_READY=1
}

# full_checks [--no-save]
full_checks() {
  run_check 1 resolve_c2_ips
  quick_checks "$@"
  run_check 3 check_persistence
  if browser_checks_on; then
    run_check 5 check_native_hosts
    run_check 6,7,12 check_browsers "$@"
  fi
  run_check 8 check_files
  run_check 9 check_hosts_block
  run_check 10 check_supply_chain
  run_check 11 check_campaign_family
  run_check 13 check_network_config
}

# --- 1. Red ---

INTERPRETERS='(node|python|python3|python3.<->|Python|bun|deno|osascript|curl|sh|bash|zsh)'
C2_IPS=(${=C2_IPS_STATIC})
typeset -gaU RESOLVED_IPS=()

# Suma a C2_IPS las direcciones que hoy tienen los dominios del atacante. Usa la red y puede
# tardar 5 s, así que solo va en la revisión completa. Sin red conserva las que ya conocía.
resolve_c2_ips() {
  local domain type answers
  local -a urls
  for domain in ${=C2_DOMAINS}; do
    for type in A AAAA; do
      urls+=("https://cloudflare-dns.com/dns-query?name=$domain&type=$type")
    done
  done
  answers=$(curl -q -s -Z -m 5 -H 'accept: application/dns-json' $urls 2>/dev/null) || true
  # Un dominio estacionado suele responder 0.0.0.0 o 127.0.0.1: contarlas convertiría en alerta
  # cualquier conexión local.
  answers=$(print -rn -- "$answers" | "$PYTHON" -I -B -c '
import ipaddress, re, sys
for data in re.findall(r"\"data\"\s*:\s*\"([0-9a-fA-F.:]+)\"", sys.stdin.read(1_000_000)):
    try:
        ip = ipaddress.ip_address(data)
    except ValueError:
        continue
    if ip.is_global and not ip.is_multicast:
        print(ip)
' 2>/dev/null) || true
  RESOLVED_IPS=(${(f)answers} $RESOLVED_IPS)
  RESOLVED_IPS=($RESOLVED_IPS[1,200])  # el atacante decide las respuestas: que no crezca sin fin
  C2_IPS=(${=C2_IPS_STATIC} $RESOLVED_IPS)
}

check_network() {
  local output line pid name remote hit result=0
  local -aU hits
  local -a family=(${=C2_IPS_FAMILY})
  # Con -p $$ siempre hay algo que listar: si no sale nada, lsof falló.
  output=$(lsof -nP +c 0 -p $$ -i -F pcn 2>/dev/null) || result=$?
  if [[ -z $output ]] || (( result > 1 )); then
    blocked 1 'las conexiones de red'
  fi
  for line in ${(f)output}; do
    case $line in
      p*) pid=${line#p} ;;
      c*) name=${${line#c}//\\x20/ } ;;
      n*'->'*)
        remote=${${line##*->}%:*}
        remote=${${remote#\[}%\]}
        if (( ${family[(Ie)$remote]} || ${C2_IPS[(Ie)$remote]} )); then
          hits+=("$remote $pid $name")
        fi
        ;;
    esac
  done
  for hit in $hits; do
    remote=${hit%% *}
    pid=${${hit#* }%% *}
    name=${hit#* * }
    if [[ $name == ${~INTERPRETERS} ]] || (( ${family[(Ie)$remote]} )); then
      finding alerta 1 c2_connection "$name $remote" "$name está conectado a un servidor de un malware conocido" \
        "$name (pid $pid) tiene una conexión abierta con $remote." "$ALERT_ACTION"
    else
      finding aviso 1 c2_shared_ip "$name $remote" "$name está conectado a una dirección que también usa un malware conocido" \
        "$name (pid $pid) tiene una conexión abierta con $remote. Es de Cloudflare y la comparten muchos sitios, \
así que puede ser normal." \
        "Si reconoces el programa y lo que tenías abierto en ese momento, márcalo como revisado. Si no, $FIND_OUT"
    fi
  done
}

# --- 2. Procesos ---

FROZEN_PIDS=()  # el centro de notificaciones congelado, para --fix

# is_shell_order ARGUMENTO…: si un shell con estos argumentos recibe una orden con -c, en vez de un archivo.
is_shell_order() {
  local word skip=0
  for word in "$@"; do
    if (( skip )); then
      skip=0
      continue
    fi
    case $word in
      (-|--)(rcfile|init-file)) skip=1 ;;  # el que sigue es un archivo, aunque se llame -c
      -restricted|--?*) ;;  # bash acepta las largas también con un solo guion
      # Después de una o viene el nombre de una opción: «zsh -ocbases archivo» no es -c, ni «-norc».
      -*) [[ ! $word =~ '^-[^oO]*c' ]] || return 0 ;|
      [-+]*[oO]) skip=1 ;;  # como en «-euo pipefail»
      -|--|[^-+]*) return 1 ;;
    esac
  done
  return 1
}

# only_mentions EJECUTABLE ORDEN: si el malware solo aparece en los argumentos, como en «rm ~/.n2/pay».
# ps no separa los argumentos y las rutas pueden llevar espacios. Si no queda claro que la del
# ejecutable ya terminó, falla, y el resultado es una alerta.
only_mentions() {
  local executable=$1 text=" $2" before word first program
  local -a words
  # Un ejecutable que se llama como un archivo del malware, como .npl, no «menciona» nada: es el malware.
  [[ -n $executable && ! " $executable" =~ $MALWARE_PROCESS && $text =~ $MALWARE_PROCESS ]] || return 1
  before=${text[2,MBEGIN]}
  first=${before%% *}
  word=${${text[MBEGIN+1,-1]}%% *}  # el resto de la ruta que tiene la señal
  [[ $before == *' '* && ${${word##*/}[1,16]} != $executable ]] || return 1

  # Un intérprete corre lo que recibe, menos un shell con -c: ahí la señal es parte de una orden,
  # y si esa orden corre el malware, es otro proceso. La orden solo dice cuál es si el ejecutable no.
  program=$executable
  [[ $program == ${~INTERPRETERS} ]] || program=${first##*/}
  if [[ $program == ${~INTERPRETERS} ]]; then
    words=(${(s: :)before})
    [[ $program == (sh|bash|zsh) ]] && is_shell_order $words[2,-1]
    return
  fi
  # Ya terminó el ejecutable, ya empezó otro argumento, o la primera palabra es un nombre sin ruta.
  [[ /$before == *"/$executable "* || $before == *' '[-/~]* || $first != */* ]]
}

# list_processes PATRÓN: deja en REPLY los procesos cuya línea lo contiene.
list_processes() {
  REPLY=$(ps -axww -o pid=,ppid=,stat=,ucomm=,command= 2>/dev/null) || true
  if [[ -z $REPLY ]]; then
    blocked 2 'la lista de procesos'
    return
  fi
  # grep elige las pocas líneas que importan: con zsh solo gastaría el triple, y esto corre cada 10 s.
  REPLY=$(print -r -- "$REPLY" | grep -aE -- "$1") || (( $? == 1 )) || blocked 2 'la lista de procesos'
}

check_processes() {
  local output line pid parent state executable command sign
  local -a frozen
  FROZEN_PIDS=()
  list_processes "$MALWARE_PROCESS|usernotification|UserNotification|NotificationCent"
  output=$REPLY
  for line in ${(f)output}; do
    sign=
    [[ ! $line =~ $MALWARE_PROCESS ]] || sign=${${MATCH#[/ ]}% }
    line=${line[1,65536]}  # una orden puede medir 1 MB, y reemplazar algo en ella tardaría minutos
    # ucomm es el nombre del ejecutable, en 16 columnas. Lo pone el sistema: a diferencia de la
    # orden, el proceso no lo puede escribir a su gusto.
    [[ $line =~ '^ *([0-9]+) +([0-9]+) +([^ ]+) +(.{16}) (.*)$' ]] || match=('?' '?' '?' '' "$line")
    pid=$match[1] parent=$match[2] state=$match[3] executable=${match[4]%% *} command=$match[5]
    if [[ -n $sign ]]; then
      [[ $pid != $$ && $parent != $$ ]] || continue
      show "$command"
      if only_mentions "$executable" "$REPLY"; then
        # Sin la orden completa: cada orden distinta sería un aviso nuevo, aunque ya se haya revisado.
        finding aviso 2 malware_mentioned "$executable $sign" 'Un programa menciona un archivo de un malware conocido' \
          "$executable (pid $pid) menciona «$sign»." \
          "Es normal si tú o tu agente lo están buscando o borrando. Si no, $FIND_OUT"
      else
        finding alerta 2 malware_process "$sign" 'Está corriendo un programa de un malware conocido' \
          "pid $pid: $REPLY" "$ALERT_ACTION"
      fi
    elif [[ $state == T* && $executable == (usernotification|UserNotification|NotificationCent) ]]; then
      FROZEN_PIDS+=($pid)
      frozen+=("${command:t} (pid $pid)")
    fi
  done
  if (( $#frozen )); then
    finding alerta 2 notifications_frozen 'centro de notificaciones' 'El centro de notificaciones está congelado' \
      "Hay malware que lo detiene para que no veas los avisos de macOS. Detenidos: ${(j:, :)frozen}." \
      "$ALERT_ACTION Después, «mac-code-guard --fix» lo vuelve a poner en marcha."
  fi
}

# Navegadores abiertos de forma que otro programa los controla: así se roban las sesiones.
check_browser_flags() {
  list_processes "$BROWSER_FLAGS"
  [[ -n $REPLY ]] || return 0  # casi siempre: así Python no arranca cada 10 s
  setopt local_options pipe_fail
  print -r -- "$REPLY" | "$PYTHON" -I -B "$LIB/browsers.py" flags --home "$HOME" 2>/dev/null | read_findings ||
    not_finished 'los navegadores abiertos' 2
}

# --- Línea base ---

BASELINE=()  # sus líneas; vacía si no hay

# load_baseline SECCIÓN: falla si no hay línea base. Si hay y no se puede leer, además lo informa:
# sin ella no se sabe si lo que cambió ya volvió a como estaba.
load_baseline() {
  local text result=0
  BASELINE=()
  text=$("$PYTHON" -I -B "$LIB/store.py" "$DATA" read baseline.txt 2>/dev/null) || result=$?
  if (( result )); then
    case $result in
      1) ;;  # no existe
      4) blocked $1 'la línea base' 'es demasiado grande o no es un archivo normal' ;;
      *) blocked $1 'la línea base' ;;
    esac
    return 1
  fi
  BASELINE=("${(@f)text}")
}

# browser_baseline_saved: si la línea base ya cargada en BASELINE tiene la parte de los navegadores. Sin ella, lo que hay
# en los navegadores no es «nuevo»: la línea base se guardó con la vigilancia apagada.
browser_baseline_saved() {
  (( ${BASELINE[(Ie)$BASELINE_MARK]} ))
}

# browser_baseline: deja en reply las líneas de la línea base que son de los navegadores: los puentes (5) y los perfiles,
# extensiones y contactos (12). Falla si no pudo leer todo, y no agrega hallazgos a los globales.
browser_baseline() {
  local file output
  local -a files FINDINGS
  local -aU BLOCKED
  list_native_hosts
  files=($reply)
  reply=()
  for file in $files; do
    if ! read_file "$file"; then
      ! why_damaged "$file" || continue  # no se revisó: cuando se entienda, será nuevo
      [[ ! -O $file ]] || blocked 5 "$file"
    fi
    show "$file"
    reply+=("NMH $REPLY")
  done
  output=$("$PYTHON" -I -B "$LIB/browsers.py" baseline --home "$HOME" --sys "$SYS" 2>/dev/null) || blocked 12 'los navegadores'
  reply+=(${(f)output})
  (( ! $#BLOCKED ))
}

# Imprime lo que hay hoy, para guardarlo como línea base. Falla si algo no se pudo leer: con
# una línea base incompleta, lo que ya estaba parecería nuevo.
# Los datos de cada línea van separados por tabuladores. Con la vigilancia de navegadores apagada, o sin el permiso que
# necesita, no guarda nada de los navegadores.
system_baseline() {
  local -a FINDINGS lines  # en las listas de abajo `blocked` escribe en estas, no en las globales
  local -aU BLOCKED
  local file browser_failed=0
  list_launch_items
  for file in $reply; do
    show "$file"
    lines+=("LA $REPLY")
  done
  if browser_checks_on; then
    browser_baseline || browser_failed=1
    lines+=($reply)
  fi
  list_network_settings
  lines+=($reply)
  list_remote_ports
  lines+=("REMOTE "$^reply)
  list_trusted_certs
  lines+=($reply)
  print -rl -- $lines
  (( ! $#BLOCKED && ! browser_failed ))
}

# --- 3. Arranque automático ---

# Deja en reply los archivos de arranque automático.
list_launch_items() {
  local folder
  reply=()
  for folder in "$HOME/Library/LaunchAgents" "$SYS/Library/LaunchAgents" "$SYS/Library/LaunchDaemons"; do
    check_path 3 "$folder"
    reply+=("$folder"/*.plist(ND))
  done
}

check_persistence() {
  local file shown content xml reason readable result has_baseline=0
  # node como palabra suelta: una ruta que termina en /node, «env node» o «sh -c "node x"».
  local runs_node='<string>([^<]*[^<[:alnum:]_.-])?node([^<[:alnum:]_./-][^<]*)?</string>'
  ! load_baseline 3 || has_baseline=1
  list_launch_items
  for file in $reply; do
    # Solo por su ruta completa: en ~/Library/LaunchAgents cualquiera puede usar el mismo nombre.
    [[ $file != "$SYS/Library/LaunchAgents/dev.maccodeguard."(launcher|bar|update).plist ]] || continue
    show "$file"
    shown=$REPLY readable=0 reason= result=0
    read_file "$file" || result=$?
    if (( ! result )) && xml=$(print -rn -- "$REPLY" | plutil -convert xml1 -o - - 2>/dev/null); then
      content=$xml readable=1
    else
      # Al menos se compara lo que se alcanzó a leer. Sin los NUL: =~ se detiene en el primero.
      content=$(print -rn -- "$REPLY" | tr -d '\0')  # zsh tardaría minutos en quitar un millón
    fi
    if [[ ${file:t} =~ '^com\.[0-9a-f]{6,}\.plist$' ]]; then
      reason='su nombre es como los que usa un malware conocido'
    elif [[ $content =~ '/Library/Caches/|\.local/bin/' ]]; then
      reason="menciona «$MATCH», que es una señal de un malware conocido"
    elif [[ $content =~ $runs_node ]]; then
      reason='corre node'
    fi
    if [[ -n $reason ]]; then
      finding alerta 3 suspicious_launch_item "$shown" 'Un programa sospechoso arranca solo con la Mac' \
        "$shown: $reason." "$ALERT_ACTION"
    elif (( result == 2 )) && [[ ! -e $file || -O $file ]]; then
      # Es de la persona, o ni eso se puede saber. Cualquier programa suyo pudo quitarle el permiso,
      # y eso no puede cerrar una alerta.
      blocked 3 "$shown"
    elif (( ! readable )); then
      # No es `blocked`: algunos son solo para root y nunca se van a poder leer. Así se puede aceptar.
      finding aviso 3 unreadable_launch_item "$shown" 'No se pudo revisar un programa que arranca solo con la Mac' \
        "$shown está dañado o no se puede leer, así que no se sabe qué ejecuta." \
        "Si reconoces de qué programa es, márcalo como revisado. Si no, $KEEP_AND_FIND_OUT"
    elif (( has_baseline && ! ${BASELINE[(Ie)LA $shown]} )); then
      finding aviso 3 new_launch_item "$shown" 'Hay un programa nuevo que arranca solo con la Mac' \
        "$shown no estaba cuando se guardó la línea base." \
        "Si acabas de instalar algo y lo reconoces, márcalo como revisado. Si no, $KEEP_AND_FIND_OUT"
    fi
  done
}

# --- 4. Archivos de inicio de la terminal ---

# check_shell_files [--no-save]: sin la opción, deja preparadas las copias nuevas para save_shell_files.
# Falla si no terminó bien: entonces esas copias no se pueden usar.
check_shell_files() {
  setopt local_options pipe_fail
  "$PYTHON" -I -B "$LIB/rcfiles.py" check --home "$HOME" --data "$DATA" "$@" 2>/dev/null | read_findings
}

# Lo que vio la última check_shell_files pasa a ser lo conocido. Solo se llama cuando ya quedó
# registrado, porque cada cambio se informa una sola vez.
save_shell_files() {
  [[ -e $DATA/rc-index.json.new ]] || return 0  # casi nunca cambia nada, y esto corre cada 10 s
  "$PYTHON" -I -B "$LIB/rcfiles.py" commit --data "$DATA" 2>/dev/null
}

# --- 5. Puentes entre el navegador y otros programas ---

# Deja en reply los archivos de los puentes. Cada uno dice qué programa puede abrir una extensión.
list_native_hosts() {
  local folders folder
  reply=()
  folders=$("$PYTHON" -I -B "$LIB/browsers.py" roots --home "$HOME" --sys "$SYS" 2>/dev/null) ||
    { (exit $?) || not_finished 'los puentes de los navegadores' 5 }  # not_finished lee el código de una tubería
  for folder in ${(f)folders}; do
    check_path 5 "$folder/NativeMessagingHosts"
    reply+=("$folder"/NativeMessagingHosts/*.[jJ][sS][oO][nN](ND))
  done
}

# why_damaged ARCHIVO: si read_file falló y aun así se abre, deja en REPLY por qué. Si no se abre, falla.
why_damaged() {
  local fd
  local -a mode
  open_path "$1" || return
  fd=$REPLY REPLY='no es un archivo normal'
  zstat -s -A mode -f $fd +mode
  exec {fd}<&-
  [[ $mode != -* ]] || REPLY='es demasiado grande'
}

check_native_hosts() {
  local file shown content reason result has_baseline=0
  # En JSON la barra también se puede escribir «\/», y cualquier letra, «\u0061». Lo primero es normal.
  # Lo segundo no, si es una letra, un número, un punto o una barra: solo sirve para esconderlos.
  local signs='\.local\\?/bin\\?/|/Library\\?/Caches\\?/'
  local hidden='\\u00(2[eEfF]|3[0-9]|[46][1-9a-fA-F]|[57][0-9aA])'
  ! load_baseline 5 || has_baseline=1
  (( ! has_baseline )) || browser_baseline_saved || has_baseline=0
  list_native_hosts
  for file in $reply; do
    show "$file"
    shown=$REPLY reason= result=0
    read_file "$file" || result=$?
    content=$(print -rn -- "$REPLY" | tr -d '\0')  # =~ se detiene en el primer NUL
    if [[ ${file:t} =~ '^com\.[0-9a-f]{6,}\.[jJ]' ]]; then
      reason='su nombre es como los que usa un malware conocido'
    elif [[ $content =~ $signs ]]; then
      reason="menciona «$MATCH», que es una señal de un malware conocido"
    elif [[ $content =~ $hidden ]]; then
      reason='esconde parte de su texto'
    fi
    if [[ -n $reason ]]; then
      finding alerta 5 malware_native_host "$shown" 'Una extensión del navegador puede abrir un programa sospechoso' \
        "$shown: $reason." "$ALERT_ACTION"
    elif (( result == 2 )) && why_damaged "$file"; then
      finding aviso 5 damaged_browser_file "$shown" 'No se entiende un archivo del navegador' \
        "$shown $REPLY, y no se pudo revisar. Si ahí hay un problema, no se puede ver." \
        "Si reconoces el programa que lo puso y ya no lo usas, puedes borrar ese archivo. Si no lo reconoces, $KEEP_AND_FIND_OUT"
    elif (( result == 2 )) && [[ ! -e $file || -O $file ]]; then  # el de otro usuario tampoco lo lee el navegador
      blocked 5 "$shown"
    elif (( has_baseline && ! ${BASELINE[(Ie)NMH $shown]} )); then
      finding aviso 5 new_native_host "$shown" 'Hay un programa nuevo que las extensiones del navegador pueden abrir' \
        "$shown no estaba cuando se guardó la línea base." \
        "Si acabas de instalar algo y lo reconoces, márcalo como revisado. Si no, $KEEP_AND_FIND_OUT"
    fi
  done
}

# --- 6, 7 y 12. Extensiones, contactos, perfiles y políticas de los navegadores ---

# check_browsers [--no-save]: deja en browsers.json cómo está cada navegador, para la ventana.
check_browsers() {
  local -a save=(--data "$DATA")
  [[ ${1-} != --no-save ]] || save=()
  load_baseline 12 || true
  setopt local_options pipe_fail
  "$PYTHON" -I -B "$LIB/browsers.py" check --home "$HOME" --sys "$SYS" $save --baseline <(print -rl -- $BASELINE) 2>/dev/null |
    read_findings && return
  not_finished 'los navegadores' 6 7 12
  # Lo que diga ese archivo es de antes: sin él, la ventana no puede decir que un navegador cumple.
  (( ! $#save )) || "$PYTHON" -I -B "$LIB/store.py" "$DATA" remove browsers.json 2>/dev/null || true
}

# --- 8. Archivos del malware ---

check_files() {
  local file result
  check_path 8 "$HOME/.local/bin"
  for file in "$HOME"/.local/bin/*(N); do
    [[ ${file:t} =~ '^[A-Za-z0-9]{8,}$' ]] || continue
    if [[ ! -e $file/bin/node ]]; then
      check_path 8 "$file/bin/node"
      continue
    fi
    show "$file"
    finding alerta 8 hidden_node "$REPLY" 'Hay un node escondido en ~/.local/bin' \
      "La carpeta $REPLY tiene su propio node, como la que crea un malware conocido." "$ALERT_ACTION"
  done

  check_path 8 "$HOME/Library/Caches"
  for file in "$HOME"/Library/Caches/*(N); do
    [[ ${file:t} =~ '^[0-9a-f]{6,}$' ]] || continue
    [[ ! -e $file || -f $file ]] || continue  # si no se puede saber qué es, lo dirá read_start
    result=0
    read_start "$file" 4000 || result=$?
    if (( result == 2 )); then
      show "$file"
      blocked 8 "$REPLY"
    elif [[ ${REPLY//$'\0'/} =~ 'require\(|function\(|eval\(' ]]; then
      show "$file"
      finding alerta 8 hidden_script "$REPLY" 'Hay un programa de JavaScript escondido en ~/Library/Caches' \
        "$REPLY es un programa con nombre de archivo temporal, como el de un malware conocido." "$ALERT_ACTION"
    fi
  done

  check_path 8 "$SYS/tmp"
  for file in "$SYS"/tmp/*flag(N); do
    [[ ${file:t} =~ '^[0-9a-f]{8,}flag$' ]] || continue
    # Sin la ruta, porque events.py trata como iguales todas las de /tmp.
    show "${file:t}"
    finding alerta 8 rat_lock_file "$REPLY" 'Un malware conocido dejó una marca de que está corriendo' \
      "El archivo $REPLY, en la carpeta /tmp, es el que usa su programa de control remoto para no abrirse dos veces." \
      "$ALERT_ACTION"
  done
}

# --- 9. Bloqueo en /etc/hosts ---

check_hosts_block() {
  local missing own
  if ! own=$("$PYTHON" -I -B "$LIB/own_list.py" "$OWN_LIST" "$SYS/etc/hosts" domains 2>/dev/null); then
    blocked 9 'tu lista de dominios y archivos' "$own"  # si no se entiende, lo que imprime es el motivo
    own=
  fi
  missing=$(awk -v domains="$C2_DOMAINS ${own//$'\n'/ }" '
    { sub(/#.*/, "") }
    $1 == "0.0.0.0" || $1 == "127.0.0.1" { for (i = 2; i <= NF; i++) blocked[$i, "IPv4"] = 1 }
    $1 == "::" || $1 == "::1" { for (i = 2; i <= NF; i++) blocked[$i, "IPv6"] = 1 }
    END {
      count = split(domains, domain, " ")
      for (i = 1; i <= count; i++) {
        if (!((domain[i], "IPv4") in blocked)) print domain[i] " (IPv4)"
        if (!((domain[i], "IPv6") in blocked)) print domain[i] " (IPv6)"
      }
    }' "$SYS/etc/hosts" 2>/dev/null) || { blocked 9 /etc/hosts; return 0 }
  if [[ -n $missing ]]; then
    finding aviso 9 hosts_unblocked /etc/hosts 'La Mac no bloquea todos los dominios de la lista' \
      "En /etc/hosts falta bloquear: ${missing//$'\n'/, }." \
      "Vuelve a instalar mac-code-guard, que agrega el bloqueo. Si no lo quitaste tú, $WHO_DID_IT"
  fi
}

# --- 10. Protecciones de los gestores de paquetes ---

# Una línea que carga shell.zsh: la misma regla que LOADS_GUARD de install/user_config.py. `source` o `.` donde va una
# orden, y después esa ruta. PLAIN es lo que no es comentario ni comillas; QUOTED, lo que hay que saltar entero.
() {
  local plain=$'[^#"\'\\\\\n]*' word=$'[^#;&| \t"\'\\\\\n]*' quoted=$'(\\\\[^\n]|"[^"\n]*"|\'[^\'\n]*\')'
  local file='MacCodeGuard/shell\.zsh' words='(then|else|do|if|builtin|command)'
  LOADS_GUARD=$'\n'"($plain($quoted$plain)*[;&|{(])?[ "$'\t'"]*(${words}[ "$'\t'"]+)*(source|\\\\?\.)[ "$'\t'"]+"
  LOADS_GUARD+=$'("[^"\n]*'"$file"$'"|\'[^\'\n]*'"$file'|$word($quoted$word)*$file)"$'[ \t;&|)}\r\n]'
}

# has_yarn: si hay yarn, de cualquier versión: el proyecto decide cuál corre. Solo mira si está, porque con cualquier orden yarn
# corre código del proyecto. ~/.yarn sola no cuenta: es una caché. Si una carpeta no se puede leer, no se sabe, y se informa.
has_yarn() {
  local node=$HOME/.nvm/versions/node corepack=$HOME/.cache/node/corepack/v1/yarn file
  local -a downloaded=("$corepack/"*(N/)) folders
  (( ! $#downloaded )) || return 0
  folders=("$SYS/opt/homebrew" "$SYS/usr/local" "$HOME/.yarn" "$HOME/.volta" "$node/"*(N-/))
  for file in "${^folders[@]}/bin/yarn"; do
    [[ ! -e $file && ! -L $file ]] || return 0
  done
  for file in "${^folders[@]}/bin/yarn" "$node" "$corepack"; do check_path 10 "$file"; done
  return 1
}

check_supply_chain() {
  local file problem= result=0 days=7 managers='npm, pnpm y bun'
  local -a yarn
  setopt local_options pipe_fail
  if read_wait || [[ -z $REPLY ]]; then
    days=$REPLY  # vacío si falló el programa: protections.py no lo acepta, y sale el aviso de abajo
  else
    blocked 10 'los días de espera que elegiste' "$REPLY"
  fi
  # Sin yarn, el texto de abajo sigue como antes: con otro, volvería a salir un aviso ya revisado.
  ! has_yarn || yarn=(yarn) managers='npm, pnpm, bun y yarn'
  "$PYTHON" -I -B "$LIB/protections.py" "$HOME" "$days" $yarn 2>/dev/null | read_findings ||
    not_finished "la configuración de $managers" 10

  file=$HOME/.zshrc
  read_file "$file" || result=$?
  if (( result == 2 )); then
    ! why_damaged "$file" || problem=$REPLY
    blocked 10 '~/.zshrc' "$problem"
  elif [[ ! $'\n'$REPLY$'\n' =~ $LOADS_GUARD ]]; then
    finding aviso 10 npm_guard_missing npm-guard 'La Terminal ya no revisa los paquetes antes de instalarlos' \
      'En ~/.zshrc falta la línea que carga MacCodeGuard/shell.zsh.' \
      "Vuelve a instalar mac-code-guard, que activa de nuevo esa protección. Si no la quitaste tú, $WHO_DID_IT"
  fi
}

# --- 11. Otras familias de «Contagious Interview» ---

check_campaign_family() {
  local file packages
  for file in "$HOME/"${^=FAMILY_HOME_FILES} "$SYS"${^=FAMILY_SYSTEM_FILES}; do
    if [[ ! -e $file && ! -L $file ]]; then
      check_path 11 "$file"
      continue
    fi
    show "$file"
    finding alerta 11 campaign_file "$REPLY" 'Hay un archivo de un malware conocido' \
      "$REPLY es de BeaverTail o de InvisibleFerret." "$ALERT_ACTION"
  done

  if packages=$(pkgutil --pkgs 2>/dev/null); then
    [[ $'\n'$packages$'\n' != *$'\n'$FAMILY_PACKAGE$'\n'* ]] || finding alerta 11 campaign_package $FAMILY_PACKAGE \
      'Está instalado un paquete falso de NVIDIA' "Con $FAMILY_PACKAGE llega el malware BeaverTail." "$ALERT_ACTION"
  else
    blocked 11 'la lista de paquetes instalados'
  fi

  setopt local_options pipe_fail
  "$PYTHON" -I -B "$LIB/tasks.py" "$HOME" 2>/dev/null | read_findings ||
    not_finished 'las tareas de VS Code' 11
}

# --- 13. Proxy, DNS, acceso remoto y certificados ---

# Deja en reply una línea «NET qué<TAB>valor» por cada ajuste de red.
list_network_settings() {
  local output service servers
  local -a services resolvers
  reply=()
  output=$(scutil --proxy 2>/dev/null) || output=
  if [[ -n $output ]]; then
    reply+=($'NET proxy\t'"$(print -r -- "$output" | awk '
      /\{$/ { depth++ }
      depth == 1 && $2 == ":" { value[$1] = $3 }  # más adentro hay listas y ajustes de otras redes
      /\}$/ { depth-- }
      END {
        count = split("HTTP HTTPS SOCKS FTP RTSP Gopher", kind, " ")
        for (i = 1; i <= count; i++)
          if (value[kind[i] "Enable"] == 1) out = out " " kind[i] "=" value[kind[i] "Proxy"] ":" value[kind[i] "Port"]
        if (value["ProxyAutoConfigEnable"] == 1) out = out " PAC=" value["ProxyAutoConfigURLString"]
        if (value["ProxyAutoDiscoveryEnable"] == 1) out = out " WPAD"
        print (out == "" ? "ninguno" : substr(out, 2))
      }')")
  else
    blocked 13 'la configuración del proxy'
  fi

  output=$(networksetup -listallnetworkservices 2>/dev/null) || output=
  [[ -n $output ]] || blocked 13 'los servicios de red'
  services=(${(f)output})
  for service in $services[2,-1]; do  # la primera línea explica el asterisco
    service=${service#\*}
    [[ $service != *Tailscale* ]] || continue  # maneja su propio DNS
    if servers=$(networksetup -getdnsservers "$service" 2>/dev/null); then
      [[ $servers != *"aren't any"* ]] || servers=automático
      reply+=("NET dns $service"$'\t'"${(j: :)${(of)servers}}")  # los mismos en otro orden no son un cambio
    else
      blocked 13 "el DNS de $service"
    fi
  done

  resolvers=("$SYS"/etc/resolver/*(N:t))
  reply+=($'NET resolver\t'"${${resolvers[*]}:-ninguno}")
}

# El puerto y el nombre de cada acceso remoto de macOS.
typeset -gA REMOTE_SERVICES=(22 'Sesión remota' 5900 'Compartir pantalla' 3283 'Administración remota')
# Una prueba no puede llamar a los de verdad. En estos no atiende nadie.
[[ -z $SYS ]] || REMOTE_SERVICES=(1 'Sesión remota' 2 'Compartir pantalla' 3 'Administración remota')

# remote_not_seen MOTIVO QUÉ_HACER: alguien tiene un puerto del acceso remoto, y no se supo si se puede entrar desde otro
# equipo. No es cosa del permiso, ni una falla: con la próxima revisión completa se puede saber.
remote_not_seen() {
  BLOCKED+=(13)
  finding info 13 check_failed remote_ports 'No se pudo ver si el acceso remoto está encendido' \
    "Un programa tiene un puerto del acceso remoto, y $1. Así no se sabe si alguien puede entrar desde otro equipo. Lo que ya \
estaba abierto sigue abierto." "$2"
}

# Deja en reply los puertos de acceso remoto abiertos a la red. Los que solo atienden a esta Mac no cuentan.
list_remote_ports() {
  local addresses port again='No hace falta nada: la vigilancia lo vuelve a mirar sola en la próxima revisión completa.'
  reply=()
  addresses=$("${SYS:+$MACGUARD_TEST_ROOT/bin/}ifconfig" 2>/dev/null) || addresses=
  print -r -- "$addresses" | "$PYTHON" -I -B "$LIB/remote_ports.py" ${(kon)REMOTE_SERVICES} 2>/dev/null |
    while read -r port; do reply+=($port); done
  case $pipestatus[2] in
    0) ;;
    3) remote_not_seen 'no contestó a tiempo' "$again Si se repite, mira qué está encendido en Ajustes → General → Compartir. \
Si ahí no hay nada encendido, cierra el programa que usa el puerto 22, 5900 o 3283." ;;
    4) remote_not_seen 'la Mac no está en ninguna red' "$again" ;;
    *) not_finished 'los puertos abiertos' 13 ;;
  esac
}

# Deja en reply una línea «CERT quién<TAB>nombre<TAB>huella» por cada certificado con confianza propia.
list_trusted_certs() {
  local who output line name
  local -a scope
  local -aU names hashes
  reply=()
  for who in administrador usuario; do
    scope=()
    [[ $who == usuario ]] || scope=(-d)
    if ! output=$(security dump-trust-settings $scope 2>&1); then
      [[ $output == *'No Trust Settings'* ]] || blocked 13 "los certificados de confianza (los de $who)"
      continue
    fi
    names=()
    for line in ${(f)output}; do
      [[ $line != 'Cert '<->': '* ]] || names+=("${line#*: }")
    done
    for name in "${names[@]}"; do
      hashes=()
      output=
      # Sin nombre, -c '' encontraría todos los certificados.
      [[ -z $name ]] || output=$(security find-certificate -a -Z -c "$name" \
        "$HOME/Library/Keychains/login.keychain-db" /Library/Keychains/System.keychain 2>/dev/null) || true
      for line in ${(f)output}; do
        [[ $line != 'SHA-256 hash: '* ]] || hashes+=(${line##* })
      done
      reply+=("CERT $who"$'\t'"$name"$'\t'"${(o)hashes}")
    done
  done
}

zmodload -F zsh/datetime b:strftime
MONTHS=(enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre)
# Cualquier programa puede llenar el llavero, también con un mismo nombre, y escribir ahí un nombre tan largo como quiera.
MAX_CERTS=20  # los que se cuentan uno por uno en un aviso
MAX_READ=60   # los que se leen en una revisión, entre todos los avisos: cada uno abre varios programas
MAX_NAME=80   # lo que se muestra de un nombre: con uno muy largo no se vería lo que va después
CERTS_LEFT=$MAX_READ

# cut_name NOMBRE: lo deja en REPLY como se muestra: si es muy largo, solo el comienzo, sin partir una letra.
cut_name() {
  local end=$MAX_NAME
  REPLY=$1
  (( $#1 > MAX_NAME )) || return 0
  repeat 3; do [[ ${1[end+1]} != [$'\x80'-$'\xbf'] ]] || (( end-- )); done
  REPLY="${1[1,end]}…"
}

# list_certs_by_age NOMBRE HUELLA…: deja en reply una línea «cuándo se creó<TAB>huella<TAB>nombre» por certificado, del más
# nuevo al más antiguo. La fecha y el nombre son los que dice el certificado. Si no hay fecha, dice por qué, y ese va al final.
# `security` encuentra también los que tienen un nombre que incluye NOMBRE: el que tiene justo ese dice «=», y el que no se
# sabe, nada.
list_certs_by_age() {
  local name=${1//\\/\\\\} start='-----BEGIN CERTIFICATE-----' missing='No se buscó cuándo se creó' pem when hash REPLY
  local -a pems said date dated unknown
  local -A created undated names
  if (( CERTS_LEFT )); then
    pems=("${(@ps:$start:)$(security find-certificate -a -p -c "$1" \
      "$HOME/Library/Keychains/login.keychain-db" /Library/Keychains/System.keychain 2>/dev/null | head -c $READ_LIMIT)}")
    shift pems  # antes del primero no hay nada
    (( $#pems > CERTS_LEFT )) || missing='No se pudo leer cuándo se creó'
  fi
  shift
  for pem in $pems[1,CERTS_LEFT]; do
    (( CERTS_LEFT-- )) || true
    # De los bytes tal como están: la huella de `x509` es la del certificado escrito otra vez, que puede ser distinta.
    hash=$(print -r -- "${pem%%-----*}" | base64 -D 2>/dev/null | openssl dgst -sha256 -r 2>/dev/null) || continue
    hash=${(U)hash%% *}
    undated[$hash]='No se pudo leer cuándo se creó'
    # Con esc_ctrl, un salto de línea que esté en el nombre se escribe \0A, y una \ se escribe dos veces.
    said=(${(f)"$(print -r -- "$start$pem" |
      openssl x509 -noout -startdate -subject -nameopt sep_multiline,utf8,esc_ctrl,sname 2>/dev/null)"}) || continue
    if [[ ${(M)#said:#    CN=*} == 1 ]]; then
      REPLY=${${(M)said:#    CN=*}#    CN=}
      [[ $REPLY == "$name" ]] && names[$hash]='=' || { cut_name "$REPLY"; names[$hash]="«$REPLY»" }
    fi
    [[ ${said[1]-} =~ '^notBefore=([A-Z][a-z]+ +[0-9]+ [0-9:]+ [0-9]+) GMT$' ]] || continue
    when=$(TZ=UTC0 strftime -r '%b %e %T %Y' "$match[1]" 2>/dev/null) || continue
    [[ $when == -1 ]] || created[$hash]=$when  # con un año imposible, strftime da -1
  done
  for hash; do
    if [[ -n ${created[$hash]-} ]]; then
      dated+=("$created[$hash] $hash")
    else
      unknown+=("${undated[$hash]-$missing}"$'\t'"$hash"$'\t'"${names[$hash]-}")
    fi
  done
  reply=()
  for when in ${(O-)dated}; do
    hash=${when#* }
    date=(${=$(strftime '%e %m %Y' ${when% *})})
    reply+=("Se creó el $date[1] de $MONTHS[$date[2]] de $date[3]"$'\t'"$hash"$'\t'"${names[$hash]-}")
  done
  reply+=($unknown)
}

# describe_cert LÍNEA: deja en REPLY el detalle del aviso de esa línea de list_trusted_certs. Con más de uno, los cuenta y dice
# de cada uno lo que ayuda a distinguirlo. Si cambia algo aquí, no vuelve a avisar: mira compared_detail, en events.py.
# Un nombre puede parecer una credencial, y entonces se oculta hasta el final de su línea: por eso va siempre al final.
describe_cert() {
  local who=${${1%%$'\t'*}#CERT } hashes=${1##*$'\t'} name=${${1#*$'\t'}%$'\t'*} line
  local -a field  # cuándo se creó, huella y nombre
  reply=('No se pudo leer cuándo se creó'$'\t'desconocida$'\t')  # sin su nombre no se encuentra
  [[ -z $hashes ]] || list_certs_by_age "$name" ${=hashes}
  cut_name "$name"
  REPLY="Agregado como $who: «$REPLY»"$'\n'
  if (( $#reply == 1 )); then
    field=("${(@ps:\t:)reply[1]}")
    REPLY+="$field[1]. Huella SHA-256: $field[2]."
    [[ $field[3] != «* ]] || REPLY+=" Se llama $field[3]"
  else
    REPLY+="Hay $#reply certificados con ese nombre"
    [[ -z ${reply:#*$'\t='} ]] || REPLY+=' o con uno que lo incluye'
    if (( $#reply > MAX_CERTS )); then
      if [[ -z ${reply:#Se creó*} ]]; then
        REPLY+=". Estos son los $MAX_CERTS más nuevos"
      else
        REPLY+=". Estos son $MAX_CERTS de ellos, y puede haber otros más nuevos"
      fi
      REPLY+='. Los demás se ven en Keychain Access'
    elif [[ $reply[1] == 'Se creó'* ]]; then
      REPLY+=', del más nuevo al más antiguo'
    fi
    REPLY+=:
    for line in $reply[1,MAX_CERTS]; do
      field=("${(@ps:\t:)line}")
      REPLY+=$'\n'"- $field[1]. Huella: ${field[2][1,12]}"
      [[ $field[3] != «* ]] || REPLY+=". Se llama $field[3]"
    done
  fi
  REPLY+=$'\n''Con un certificado así se pueden leer y falsificar sitios seguros.'
}

check_network_config() {
  local line key now before seen
  local -a certs
  load_baseline 13 || true

  list_network_settings
  for line in $reply; do
    key=${line%%$'\t'*} now=${line#*$'\t'}
    before=${(M)BASELINE:#$key$'\t'*}
    if [[ -n $before ]]; then
      before=${before#*$'\t'}
      [[ $now != $before ]] || continue
      seen=$(print -rn -- "$now" | /usr/bin/shasum -a 256)  # sin ella, una alerta revisada no nota que cambió un puerto
      finding alerta 13 network_changed "${key#NET }" "Cambió la configuración de red: ${key#NET }" \
        "Antes: $before. Ahora: $now. Con un cambio así se puede desviar o leer tu tráfico."$'\n'"Huella: ${seen[1,12]}." \
        "$IF_YOU_DID_IT, $NOT_ASKED Si no, $ALERT_STEPS"
    elif [[ $key == 'NET proxy' && $now != ninguno ]]; then
      finding aviso 13 proxy_configured proxy 'Tu tráfico de internet pasa por un proxy' \
        "Proxy configurado: $now. Quien lo controla puede ver a dónde te conectas." \
        "$IF_YOU_PUT_IT o es de tu trabajo, $NOT_ASKED Si no, $KEEP_AND_FIND_OUT"
    fi
  done

  list_remote_ports
  for line in $reply; do
    if (( ! $#BASELINE || ${BASELINE[(Ie)REMOTE $line]} )); then
      finding aviso 13 remote_access $line "Esta Mac acepta acceso remoto: $REMOTE_SERVICES[$line]" \
        "$REMOTE_SERVICES[$line] está encendido (puerto $line)." \
        "Si no lo usas, apágalo en Ajustes → General → Compartir. Si no lo encendiste tú, $WHO_DID_IT"
    else
      finding alerta 13 remote_access_enabled $line "Se encendió el acceso remoto en esta Mac: $REMOTE_SERVICES[$line]" \
        "$REMOTE_SERVICES[$line] (puerto $line) estaba apagado cuando se guardó la línea base." \
        "$IF_YOU_DID_IT, $NOT_ASKED Si no, $ALERT_STEPS"
    fi
  done

  list_trusted_certs
  certs=($reply)
  CERTS_LEFT=$MAX_READ
  for line in $certs; do
    (( ! ${BASELINE[(Ie)$line]} )) || continue
    describe_cert "$line"
    finding aviso 13 custom_trust_cert "$line" 'Esta Mac confía en un certificado que alguien agregó' "$REPLY" \
      "Si lo agregaste tú (por ejemplo, con mkcert o Proxyman) o es de tu trabajo, $NOT_ASKED \
Si no, $KEEP_AND_FIND_OUT"
  done
}
