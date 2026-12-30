# Ayudas para las pruebas en zsh. La carga tests/run.zsh, que también borra lo temporal.

REPO=${${(%):-%x}:A:h:h}

# Crea $T: home/ (el HOME falso), root/ (en lugar de /) y bin/ (comandos simulados).
# Deja el resultado en la variable T, así que no se llama dentro de $(…).
make_home() {
  T=$(mktemp -d "$TMPDIR/home.XXXXXX")
  mkdir -p "$T/home/Library/Application Support" "$T/root/"{Library,etc,tmp} "$T/bin"
}

# stub NOMBRE SALIDA: un comando simulado que imprime SALIDA y termina bien.
stub() {
  print -r -- "#!/bin/sh
printf '%s\\n' ${(qq)2}" > "$T/bin/$1"
  chmod +x "$T/bin/$1"
}

# not ORDEN…: falla si la orden termina bien. Escribir `! orden` no sirve: zsh no lo cuenta como error,
# y la prueba seguiría como si nada.
not() {
  if "$@"; then
    print -r -- "Esto no debía cumplirse: $*"
    return 1
  fi
}

# real_pauses PROGRAMA ARGUMENTO…: corre un programa que, en lugar de lo suyo, espera cuatro veces con su `pause` de verdad:
# overrides.zsh se carga cuando ya existe. Falla si alguna no esperó lo que se le pidió, o si dijo algo.
real_pauses() {
  local said wrong
  print -r -- 'for seconds in 1 0.5 0.2 0.1; do
    started=$EPOCHREALTIME
    pause $seconds
    print -r -- "$seconds $(( EPOCHREALTIME - started ))"
  done > "$MACGUARD_TEST_ROOT/waited"
  exit 0' > "$T/overrides.zsh"
  said=$("$@" 2>&1)
  # Con la Mac ocupada puede tardar más de lo que se le pide, pero nunca menos.
  wrong=$(awk '$2 < $1 - 0.01 || $2 > $1 + 5; END { if (NR != 4) print NR " esperas" }' "$T/waited")
  [[ -z $said$wrong ]] || { print -r -- "Esperó mal: $wrong"$'\n'"Dijo: $said"; return 1; }
}

# run_guard ARGS…: corre mac-code-guard.zsh contra $T en vez del sistema real.
run_guard() {
  HOME="$T/home" MACGUARD_TEST_ROOT="$T" /bin/zsh -f "$REPO/src/mac-code-guard.zsh" "$@"
}

# guard ARGUMENTO…: corre el comando. Deja lo que imprime en OUT y su código en CODE.
guard() {
  CODE=0
  OUT=$(run_guard "$@" 2>&1) || CODE=$?
}

# says TEXTO…: lo último que imprimió `guard` contiene cada TEXTO, y ningún error de Python.
says() {
  local text
  for text in "$@"; do
    [[ $OUT == *"$text"* ]] && continue
    print -r -- "Falta «$text» en: $OUT"
    return 1
  done
  [[ $OUT != *(Traceback|Errno|.py:)* ]] || { print -r -- "Error a la vista: $OUT"; return 1; }
}
exits() {
  (( CODE == $1 )) && return
  print -r -- "Salió con $CODE y no con $1: $OUT"
  return 1
}
one_line() { [[ -n $OUT && $OUT != *$'\n'* ]] || { print -r -- "No es una línea: $OUT"; return 1; }; }

# --- Una Mac simulada ---
#
# setup reemplaza todos los comandos que preguntan por el estado del sistema, así que el real no influye.

# script NOMBRE CÓDIGO: un comando simulado que corre CÓDIGO en sh.
script() {
  print -r -- $'#!/bin/sh\n'"$2" > "$T/bin/$1"
  chmod +x "$T/bin/$1"
}

# setup [CARPETA]: una Mac limpia con las protecciones instaladas. CARPETA es el nombre del HOME.
setup() {
  make_home
  [[ -z ${1-} ]] || mv "$T/home" "$T/$1"
  export HOME="$T/${1:-home}" MACGUARD_TEST_ROOT=$T
  source "$REPO/src/lib/common.zsh"
  source "$REPO/src/lib/indicators.zsh"
  source "$REPO/src/lib/checks.zsh"

  SUPPORT="$HOME/Library/Application Support"
  mkdir -p "$HOME/"{Library/{LaunchAgents,Caches,Preferences/pnpm},.local/bin} \
    "$T/root/"{Library/{LaunchAgents,LaunchDaemons},var/tmp,opt/homebrew/bin,usr/local/bin}
  print -rl -- '//registry.npmjs.org/:_authToken=x' 'min-release-age=7' 'strict-allow-scripts=true' > ~/.npmrc
  print -r -- 'minimumReleaseAge: 10080' > ~/Library/Preferences/pnpm/config.yaml
  print -rl -- '[install]' 'minimumReleaseAge = 604800' > ~/.bunfig.toml
  print -rl -- 'npmMinimalAgeGate: 10080' 'enableScripts: false' > ~/.yarnrc.yml
  print -r -- 'source "/Library/Application Support/MacCodeGuard/shell.zsh"' > ~/.zshrc
  print -rl -- '127.0.0.1 localhost' "0.0.0.0 $C2_DOMAINS" ":: $C2_DOMAINS" > "$T/root/etc/hosts"

  touch "$T/"{connections,processes,services}
  connection rapportd 100 140.82.112.3:443
  process 100 S rapportd /usr/libexec/rapportd
  process 101 S usernotification /System/Library/PrivateFrameworks/X.framework/Support/usernotificationsd
  service Wi-Fi
  network ::ffff:127.0.0.1
  proxy ''
  script lsof "cat '$T/connections'"
  script ps "cat '$T/processes'"
  script networksetup "case \$1 in
      -listallnetworkservices) echo 'An asterisk (*) denotes that a network service is disabled.'; cut -d'|' -f1 '$T/services' ;;
      -getdnsservers) awk -F'|' -v name=\"\$2\" '\$1 == name {
        print (\$2 ? \$2 : \"There aren\\047t any DNS Servers set on \" name \".\") }' '$T/services' ;;
    esac"
  script security "case \$1 in
      dump-trust-settings) cat '$T/certs'\"\$2\" 2>/dev/null ||
        { echo 'SecTrustSettingsCopyCertificates: No Trust Settings were found.' >&2; exit 1; } ;;
      find-certificate) echo 'SHA-256 hash: ABC123'; echo 'SHA-1 hash: FFF' ;;
    esac"
  stub pkgutil com.apple.pkg.CLTools_Executables
  script curl 'exit 7'
  local name
  for name in sudo dscacheutil killall; do  # cambiarían la Mac de verdad: la prueba que use uno lo reemplaza
    script $name "echo $name >> '$T/forbidden'; exit 99"
  done
}

# --- Estado simulado ---

# programa, pid, destino
connection() { print -rl -- "p$2" "c$1" f20 "n192.168.1.5:50000->$3" >> "$T/connections"; }
# pid, estado, ejecutable, orden
process() { printf '%5d %5d %-4s %-16s %s\n' $1 ${PARENT:-1} $2 "$3" "$4" >> "$T/processes"; }
# nombre, DNS
service() { print -r -- "$1|${2-}" >> "$T/services"; }

# network [DIRECCIÓN]: la que tiene esta Mac en la red. Sin ella, la Mac no está en ninguna.
# La de setup es 127.0.0.1 escrita en v6: no empieza con «127.», así que se llama de verdad y nada sale de esta Mac.
network() {
  stub ifconfig "lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384
	inet 127.0.0.1 netmask 0xff000000
	inet6 ::1 prefixlen 128
	inet6 fe80::1%lo0 prefixlen 64 scopeid 0x1
en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
	inet6 fe80::1c2b:3aff:fe4d:5e6f%en0 prefixlen 64 secured scopeid 0xb${1:+
	inet6 $1 prefixlen 64}"
}

# remote_access SERVICIO [PUERTO [silent]]: ese acceso remoto está encendido, en un puerto libre o en ese. Atiende un programa
# de verdad, solo en 127.0.0.1, hasta `kill $SERVER`. Con silent tiene el puerto y no contesta. Deja el puerto en REPLY.
remote_access() {
  rm -f "$T/port"
  "$PYTHON" -I -B -c 'import os, signal, socket, sys
signal.alarm(120)  # por si nadie lo cierra
server = socket.socket()
server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
server.bind(("127.0.0.1", int(sys.argv[2])))
if sys.argv[3] != "silent":
    server.listen()
with open(sys.argv[1] + ".new", "w") as file:
    file.write(str(server.getsockname()[1]))
os.rename(sys.argv[1] + ".new", sys.argv[1])
signal.pause()' "$T/port" ${2:-0} "${3-}" < /dev/null > "$T/server.txt" 2>&1 &
  SERVER=$!
  repeat 200; do
    [[ ! -f $T/port ]] || break
    sleep 0.05
  done
  [[ -f $T/port ]] || { print -r -- "Nadie atiende: $(<"$T/server.txt")"; return 1; }
  REPLY=$(<"$T/port")
  REMOTE_SERVICES[$REPLY]=$1
}

# nombre, [-d]
trusted_cert() { print -rl -- 'Number of trusted certs = 1' "Cert 0: $1" '   Number of trust settings : 1' > "$T/certs${2-}"; }

# security_reads LLAVERO CONFIANZA: `security` contesta con los archivos N.name, N.hash y N.pem de la carpeta LLAVERO, y dice
# que esta Mac confía en lo que diga CONFIANZA, o CONFIANZA-d para toda la Mac. Como el de verdad, con -c encuentra cada nombre
# que incluye ese texto, y no solo el que es igual.
security_reads() {
  script security "cd '$1' || exit
    if [ \$1 = dump-trust-settings ]; then
      cat '$2'\"\$2\" 2>/dev/null && exit
      echo 'SecTrustSettingsCopyCertificates: No Trust Settings were found.' >&2
      exit 1
    fi
    kind=hash
    while [ \$# -gt 0 ]; do case \$1 in -c) name=\$2; shift ;; -p) kind=pem ;; esac; shift; done
    for file in *.name; do
      IFS= read -r have < \$file
      case \$have in *\"\$name\"*) set -- \"\$@\" \"\${file%name}\$kind\" ;; esac
    done
    [ \$# = 0 ] || cat \"\$@\""
}

# proxy DIRECCIÓN: sin dirección, ninguno.
proxy() {
  local enabled=${1:+1}
  stub scutil "<dictionary> {
  ExceptionsList : <array> {
    0 : *.local
  }
  HTTPSEnable : ${enabled:-0}
  HTTPSPort : 8080
  HTTPSProxy : ${1:-1.1.1.1}
  __SCOPED__ : <dictionary> {
    en7 : <dictionary> {
      HTTPEnable : 1
      HTTPProxy : 9.9.9.9
    }
  }
}"
}

# own_list [LÍNEA…]: la lista propia, donde la deja la instalación.
own_list() {
  mkdir -p "$ROOT_DIR/etc"
  print -rl -- "$@" > "$ROOT_DIR/etc/own-list"
}

# wait_of TEXTO: los días de espera que eligió la persona, donde los deja wait-days.zsh.
wait_of() {
  mkdir -p "$ROOT_DIR/etc"
  print -r -- "$1" > "$ROOT_DIR/etc/wait-days"
}

# launch_item RUTA ARGUMENTO…
launch_item() {
  print -r -- "<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" \"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">
<plist version=\"1.0\"><dict><key>ProgramArguments</key><array>
<string>${(j:</string><string>:)@[2,-1]}</string></array></dict></plist>" > "$1"
}

# task CARPETA ORDEN [RUNON]: una tarea de VS Code en ~/CARPETA.
task() {
  mkdir -p "$HOME/$1/.vscode"
  print -r -- '{
  // See https://go.microsoft.com/fwlink/?LinkId=733558
  "tasks": [{"label": "x", "command": "'$2'", "runOptions": {'${3-'"runOn": "folderOpen"'}'}}]
}' > "$HOME/$1/.vscode/tasks.json"
}

# baseline [LÍNEA…]: la guarda como línea base.
baseline() {
  mkdir -p "$DATA"
  print -rl -- "$@" > "$DATA/baseline.txt"
}

# watch_browsers: la opción de vigilar el navegador encendida y la vigilancia con Acceso total al disco.
watch_browsers() {
  mkdir -p "$DATA" "$HOME/Library/Application Support/com.apple.TCC"
  print on > "$DATA/browser-watch"
  print x > "$HOME/Library/Application Support/com.apple.TCC/TCC.db"
  browser_watch_on
}

# native_host CARPETA NOMBRE PROGRAMA: un puente entre el navegador de esa carpeta y un programa.
native_host() {
  mkdir -p "$1/NativeMessagingHosts"
  print -r -- '{"name": "x", "path": "'$3'", "type": "stdio", "allowed_origins": []}' > "$1/NativeMessagingHosts/$2.json"
}

# extension ORIGEN: Chrome tiene una sola extensión, con ese número de origen (4: sin empaquetar).
extension() {
  mkdir -p "$SUPPORT/Google/Chrome/Default"
  print -r -- '{"extensions": {"settings": {"'${(l:32::a:)}'": {"location": '$1', "manifest": {"name": "x"},
    "from_webstore": true}}}}' > "$SUPPORT/Google/Chrome/Default/Preferences"
}

all_checks() {
  check_network
  check_processes
  check_browser_flags
  check_persistence
  check_native_hosts
  check_browsers
  check_files
  check_hosts_block
  check_supply_chain
  check_campaign_family
  check_network_config
}

# --- Comprobaciones ---

reset() { FINDINGS=() BLOCKED=(); }

print_findings() {
  print -r -- "$1. Hallazgos: $#FINDINGS"
  (( ! $#FINDINGS )) || print -rl -- "${(@)FINDINGS//$'\0'/ | }"
}

nothing() {
  (( ! $#FINDINGS && ! $#BLOCKED )) && return
  print_findings 'No debía haber nada'
  return 1
}

# found NIVEL SECCIÓN CÓDIGO [TEXTO…]: hay un hallazgo así, y contiene cada TEXTO.
found() {
  local item text
  for item in "${FINDINGS[@]}"; do
    [[ $item == "$1"$'\0'"$2"$'\0'"$3"$'\0'* ]] || continue
    for text in "${@[4,-1]}"; do
      [[ $item == *"$text"* ]] || continue 2
    done
    return 0
  done
  print_findings "Falta: $*"
  return 1
}

# Lo que dice «Qué hacer», entero: `found` busca también el final de cada campo. Aquí van escritos otra vez, para que cambiar
# uno en el programa se note.
SAFE_STEPS='desconecta la Mac de internet, no escribas contraseñas en ella y no borres nada. Desde otro equipo, cambia tus '
SAFE_STEPS+='contraseñas y cierra tus sesiones.'
DO_NOW=$'\0'"Haz esto ahora: $SAFE_STEPS"$'\0'
FROM_WHERE='averigua de dónde salió. Si no lo logras, trátalo como una alerta.'
SOURCE="no lo borres: $FROM_WHERE"
NOT_ASKED='y no te lo pidieron en una entrevista, una oferta de trabajo o una página web, márcalo como revisado.'
AUTHOR='averigua qué programa lo hizo. Si no lo logras, trátalo como una alerta.'
OUR_FAULT='es una falla de mac-code-guard: cuéntala en su repositorio, sin contraseñas ni llaves.'

# only …: como found, y no hay otro. Después empieza de cero.
only() {
  found "$@"
  if (( $#FINDINGS != 1 )); then
    print_findings "Solo debía estar: $*"
    return 1
  fi
  reset
}

# save SECCIÓN REVISIÓN: revisa y guarda lo que encontró, como lo hará el programa.
save() {
  reset
  $2
  print -rn -- "${(j::)FINDINGS}" |
    "$PYTHON" -I -B "$LIB/events.py" "$DATA" reconcile --sections $1 --blocked "${(j:,:)BLOCKED}"
}

# pending CÓDIGO: hay algo así abierto y sin revisar. Una alerta que ya no se ve no cuenta, aunque espere a una persona.
pending() {
  "$PYTHON" -I -B "$LIB/events.py" "$DATA" pending | "$PYTHON" -I -c '
import json, sys
sys.exit(not any(entry["code"] == sys.argv[1] and entry["state"] != "resolved" for entry in json.load(sys.stdin)))' $1
}

# review_all: marca como revisado todo lo que está pendiente.
review_all() {
  local key
  for key in $("$PYTHON" -I -B "$LIB/events.py" "$DATA" pending | sed -n 's/.*"key": "\(.*\)".*/\1/p'); do
    "$PYTHON" -I -B "$LIB/events.py" "$DATA" review $key
  done
}

# stays_open SECCIÓN REVISIÓN CÓDIGO PERMISOS RUTA: la alerta no se cierra si RUTA deja de poder leerse.
stays_open() {
  save $1 $2
  pending $3
  chmod $4 "$5"
  save $1 $2
  chmod 700 "$5"
  if [[ "$BLOCKED" != $1 ]] || ! pending $3; then
    print_findings "$3 se cerró con chmod $4 ${5#$T}. BLOCKED=[$BLOCKED]"
    return 1
  fi
  reset
}
