# La app lanzadora y el programa que la compila.
#
# Se compila de verdad una sola vez para todo el archivo, en una carpeta de caché de la prueba. La única lanzadora
# que se corre es la de --test-script, con un guion inofensivo que termina solo antes de 20 s. La de verdad
# solo se mira: macOS no deja que la inicie otro programa que launchd, y cada intento queda guardado como un cierre
# inesperado. Las pruebas que compilan muchas veces usan un compilador simulado.

source "$REPO/tests/build.zsh"

BUILT=$TMPDIR/launcher
CLONE=$BUILT/clone
HOUSE="$BUILT/Casa d'Ñandú"  # el HOME de quien compila: con una tilde, el compilador de Swift se puede caer
STAGE=$HOUSE/Library/Caches/mac-code-guard-build/stage
REAL=$STAGE/MacCodeGuard.app
TEST_APP=${STAGE:h}/test/MacCodeGuard.app
LAUNCHER=$TEST_APP/Contents/MacOS/MacCodeGuard
SCRIPT=$HOUSE/guion.zsh

# $LIMIT ORDEN…: a los 10 s la mata un hijo suyo. Una alarma no sirve: mientras la lanzadora espera señales, macOS
# no la termina con ninguna otra. El hijo se va en cuanto cambia su padre, así que nunca mata a otro proceso.
LIMIT=(/usr/bin/perl -e '
  my $pid = $$;
  if (!fork) {
    open $_, ">", "/dev/null" for *STDOUT, *STDERR;
    for (1 .. 100) { select undef, undef, undef, 0.1; exit if getppid != $pid }
    kill KILL => $pid;
    exit;
  }
  exec { $ARGV[0] } @ARGV')

ID=dev.maccodeguard.launcher
INSTALLED='/Library/Application Support/MacCodeGuard'

# Una detrás de la otra: el compilador de Apple usa 1.2 GB cada vez.
compile_for_real() {
  mkdir -p "$HOUSE" &&
    clone "$CLONE" &&
    only_app "$CLONE" launcher "$BUILT/modules" &&
    git -C "$CLONE" -c init.defaultBranch=main init -q &&
    git -C "$CLONE" add -A &&
    git -C "$CLONE" status --porcelain --ignored > "$BUILT/status-before" &&
    cd "$CLONE" &&
    HOME="$HOUSE" zsh install/build.zsh &&
    HOME="$HOUSE" zsh install/build.zsh --test-script "$SCRIPT" &&
    git -C "$CLONE" status --porcelain --ignored > "$BUILT/status-after"
}

# compiled: la app de verdad y la lanzadora de prueba ya existen.
compiled() {
  [[ -e $BUILT ]] || (alone compile_for_real) > "$TMPDIR/launcher-log" 2>&1 || true
  if [[ ! -x $REAL/Contents/MacOS/MacCodeGuard || ! -x $LAUNCHER ]]; then
    cat "$TMPDIR/launcher-log"
    return 1
  fi
  not contains "$LAUNCHER" "$INSTALLED"  # si no, las pruebas correrían la vigilancia de verdad
}

# guion CÓDIGO: lo que corre la lanzadora de prueba, en zsh.
guion() { print -r -- "$1" > "$SCRIPT"; }

# exits CÓDIGO ORDEN…
exits() {
  local code=0
  "${@[2,-1]}" || code=$?
  same "código $code" "código $1"
}

# --- Lo que recibe la vigilancia ---

test_child_environment_is_clean() {
  compiled
  guion '/usr/bin/env'
  local home=$(/usr/bin/perl -e 'print +(getpwuid $<)[7]') temporary=$(getconf DARWIN_USER_TEMP_DIR)
  local expected=$(cd / && /usr/bin/env -i PATH=/usr/bin:/bin:/usr/sbin:/sbin HOME="$home" USER="$(id -un)" \
    LANG=es_ES.UTF-8 TMPDIR="$temporary" /bin/zsh -f "$SCRIPT" --watch)
  print -r -- 'print -r -- "se leyó .zshenv"' > "$BUILT/.zshenv"
  # Con DIRHELPER_USER_DIR_SUFFIX, macOS responde otra carpeta temporal a un programa sin protección, y la crea.
  local suffix=$(mktemp -d "${temporary}mac-code-guard-test-XXXXXX")
  # Con env -i, si la prueba falla no imprime las variables de quien la corre, que pueden ser secretas.
  local found=$(/usr/bin/env -i ZDOTDIR=$BUILT MACGUARD_TEST_ROOT=$BUILT FOO=x HOME=/x USER=x LOGNAME=x PATH=/x LANG=C \
    LC_ALL=C TMPDIR=/x DIRHELPER_USER_DIR_SUFFIX=${suffix:t} $LIMIT "$LAUNCHER")
  rmdir "$suffix"
  same "$found" "$expected"
}

test_arguments_are_ignored() {
  compiled
  guion 'print -rl -- "$0" $# "$@" "rcs $options[rcs]"'
  same "$($LIMIT "$LAUNCHER" --otro /bin/ls)" "$SCRIPT"$'\n1\n--watch\nrcs off'
}

test_child_gets_only_the_basics() {
  compiled
  guion 'pwd
IFS= read -r line; print -r -- "entrada: «$line»"
for fd in {3..9}; do { : <&$fd } 2>/dev/null && print -r -- "descriptor abierto: $fd"; done
print -ru2 -- "salida de errores"'
  cd "$BUILT"
  same "$($LIMIT "$LAUNCHER" 2>&1 < "$SCRIPT" 3< "$SCRIPT" 9< "$SCRIPT")" $'/\nentrada: «»\nsalida de errores'
}

# Quien abre la lanzadora puede dejarle señales ignoradas o bloqueadas, y se heredan. También la de «terminó un hijo»:
# si siguiera ignorada, no se sabría con qué código salió la vigilancia.
test_ignored_signals_are_not_inherited() {
  compiled
  guion '/usr/bin/perl -MPOSIX -e '\''
  my ($none, $blocked) = (POSIX::SigSet->new, POSIX::SigSet->new);
  sigprocmask(SIG_BLOCK, $none, $blocked);
  for my $number (1 .. 31) { print "bloqueada: $number\n" if $blocked->ismember($number) }
  for my $name (sort keys %SIG) {  # la de FPE la ignora el propio perl
    print "ignorada: $name\n" if ($SIG{$name} // "") eq "IGNORE" && $name ne "FPE";
  }'\''
exit 7'
  local output code=0
  output=$($LIMIT /usr/bin/perl -MPOSIX -e '
    for my $name (keys %SIG) { $SIG{$name} = "IGNORE" unless $name =~ /^(KILL|STOP|NUM.*)$/ }
    my $all = POSIX::SigSet->new; $all->fillset; sigprocmask(SIG_BLOCK, $all);
    exec { $ARGV[0] } @ARGV' "$LAUNCHER") || code=$?
  same "$output, código $code" ', código 7'
}

# ports.py muestra NOMBRE: los tipos de excepción de Mach que tienen un puerto en ese proceso.
# ports.py pone ORDEN…: corre la orden como hija de un proceso que puso un puerto suyo en todos los que pudo.
# Con el comportamiento 2, un aviso no llevaría acceso a ningún proceso. Aquí no falla nada ni se recibe ninguno.
PORTS='import ctypes, subprocess, sys
system = ctypes.CDLL(None)
me = ctypes.c_uint.in_dll(system, "mach_task_self_")
found = []
if sys.argv[1] == "pone":
    port = ctypes.c_uint()
    assert system.mach_port_allocate(me, 1, ctypes.byref(port)) == 0
    assert system.mach_port_insert_right(me, port, port, 20) == 0
for number in range(1, 32):
    if sys.argv[1] == "pone":
        error = system.task_set_exception_ports(me, 1 << number, port, 2, 0)
        used = True
    else:
        count = ctypes.c_uint(32)
        masks, ports, behaviors, flavors = ((ctypes.c_uint * 32)() for _ in range(4))
        error = system.task_get_exception_ports(me, 1 << number, masks, ctypes.byref(count), ports, behaviors, flavors)
        used = any(ports[:count.value])
    if error and number > 13: continue  # macOS no tiene ese tipo
    if error: sys.exit(f"tipo {number}: error {error}")
    if used: found.append(number)
print("padre" if sys.argv[1] == "pone" else sys.argv[2], *found, flush=True)
if sys.argv[1] == "pone": sys.exit(subprocess.run(sys.argv[2:]).returncode)
'

# Si un proceso falla, su puerto de excepciones puede recibir el control de él. Se heredan, así que quien abre la
# lanzadora podría quedarse con un proceso que tiene Acceso total al disco.
test_exception_ports_are_not_inherited() {
  compiled
  local python="${(qq)PYTHON} -I -B ${(qq)BUILT}/ports.py"
  print -r -- "$PORTS" > "$BUILT/ports.py"
  guion "$python muestra hijo; exec $python muestra zsh"
  local all='1 2 3 4 5 6 7 8 9 10 11 12 13'
  # Sin la lanzadora sí llegan: así se sabe que la prueba los ve.
  same "$("$PYTHON" -I -B "$BUILT/ports.py" pone $LIMIT /bin/zsh -f "$SCRIPT")" "padre $all"$'\n'"hijo $all"$'\n'"zsh $all"
  same "$("$PYTHON" -I -B "$BUILT/ports.py" pone $LIMIT "$LAUNCHER")" "padre $all"$'\nhijo\nzsh'
}

# launchd termina todo el grupo cuando muere la lanzadora: por eso la vigilancia tiene que quedarse en él.
test_launcher_stays_as_parent_in_the_same_group() {
  compiled
  guion 'ps -o comm= -p $PPID; [[ $(ps -o pgid= -p $$) == $(ps -o pgid= -p $PPID) ]] && print "mismo grupo"'
  same "$($LIMIT "$LAUNCHER")" "$LAUNCHER"$'\nmismo grupo'
}

# --- Cómo termina ---

test_exit_code_is_the_one_of_the_child() {
  compiled
  guion 'exit 0'
  exits 0 $LIMIT "$LAUNCHER"
  guion 'kill -KILL $$'
  exits 137 $LIMIT "$LAUNCHER"
  guion 'kill -TERM $$'
  exits 143 $LIMIT "$LAUNCHER"
  guion 'exit 5'
  repeat 20; do exits 5 $LIMIT "$LAUNCHER"; done  # termina enseguida: no se puede perder el aviso
}

# start_launcher: queda corriendo con un guion que dura 10 s, y ya empezó.
start_launcher() {
  rm -f "$BUILT/child"
  guion "print \$\$ > ${(qq)BUILT}/child
repeat 100; do sleep 0.1; done"
  $LIMIT "$LAUNCHER" &
  LAUNCHED=$!
  repeat 100; do
    [[ ! -s $BUILT/child ]] || return 0
    sleep 0.05
  done
  return 1
}

# ended_by SEÑAL ORDEN…: sale con 128 más el número de la señal. Con HUP, zsh también puede salir con 1.
ended_by() {
  local code=0 expected=$(( 127 + ${signals[(i)$1]} ))
  "${@[2,-1]}" || code=$?
  [[ $1 != HUP || $code != 1 ]] || return 0
  same "$1: código $code" "$1: código $expected"
}

test_sigterm_reaches_child() {
  compiled
  local signal
  typeset -F SECONDS
  for signal in TERM INT HUP; do
    start_launcher
    SECONDS=0
    kill -$signal $LAUNCHED
    ended_by $signal wait $LAUNCHED
    not kill -0 $(<"$BUILT/child") 2>/dev/null
    (( SECONDS < 8 ))  # el guion dura 10
  done
}

# La señal ya está esperando cuando la lanzadora empieza, antes de que exista la vigilancia.
test_signal_that_arrives_before_the_child_ends_both() {
  compiled
  rm -f "$BUILT/child"
  guion "print \$\$ > ${(qq)BUILT}/child
repeat 100; do sleep 0.1; done"
  local signal
  typeset -F SECONDS=0
  for signal in TERM INT HUP; do
    ended_by $signal $LIMIT /usr/bin/perl -MPOSIX -e '
      my $number = shift;
      sigprocmask(SIG_BLOCK, POSIX::SigSet->new($number));
      kill $number, $$;
      exec { $ARGV[0] } @ARGV' $(( ${signals[(i)$signal]} - 1 )) "$LAUNCHER"
  done
  (( SECONDS < 8 ))  # el guion dura 10
  [[ ! -s $BUILT/child ]] || not kill -0 $(<"$BUILT/child") 2>/dev/null
}

# SIGTERM en 60 momentos distintos del arranque: 15 es que murió antes de abrir la vigilancia; 143, que la terminó.
test_signal_during_startup_leaves_nothing_running() {
  compiled
  guion 'repeat 100; do sleep 0.1; done'
  /usr/bin/perl -MPOSIX -MTime::HiRes=sleep,time -e '
    for my $step (0 .. 59) {
      my $pid = fork;
      if (!$pid) { setpgrp; exec { $ARGV[0] } @ARGV; exit 99 }
      sleep($step / 2000);
      kill TERM => $pid;
      my $limit = time + 2;
      sleep 0.005 while waitpid($pid, WNOHANG) == 0 && time < $limit;
      my $code = $? & 127 || $? >> 8;
      sleep 0.02 while kill(0, -$pid) && time < $limit;
      next if ($code == 15 || $code == 143) && !kill(0, -$pid);
      print "a los ", $step / 2, " ms: código $code, y quedó algo corriendo\n";
      kill KILL => -$pid;
      exit 1;
    }' "$LAUNCHER"
}

test_failure_to_start_is_one_line_and_exit_1() {
  compiled
  guion 'print "no debía correr"'
  local output code=0
  # Sin permiso para crear otro proceso.
  output=$($LIMIT /bin/zsh -fc 'ulimit -u 1; exec "$1"' _ "$LAUNCHER" 2>&1) || code=$?
  same $code 1
  [[ $output == 'MacCodeGuard no pudo abrir la vigilancia: '* && $output != *$'\n'* ]] || same "$output" 'una línea'
}

# --- La app ---

test_hardened_runtime() {
  compiled
  local app copy=$BUILT/not-hardened
  for app in "$REAL" "$TEST_APP"; do
    has_the_icon "$app"
    [[ $(codesign -dv "$app" 2>&1) == *'flags=0x10002(adhoc,runtime)'* ]]
    same "$(codesign -d --entitlements - "$app" 2>/dev/null)" ''
  done
  guion 'print listo'
  same "$($LIMIT /usr/bin/env DYLD_PRINT_LIBRARIES=1 "$LAUNCHER" 2>&1)" listo
  cp "$LAUNCHER" "$copy"  # la misma, sin protección, sí obedece la variable
  codesign -f -s - "$copy" 2>/dev/null
  [[ $($LIMIT /usr/bin/env DYLD_PRINT_LIBRARIES=1 "$copy" 2>&1) == *libSystem* ]]
}

# Es el único programa con Acceso total al disco: nadie puede iniciarlo a mano, con lo que quiera ya preparado.
test_only_launchd_can_start_the_real_launcher() {
  compiled
  make_home
  fast_clone "$T/repo"
  build "$T/repo"
  built_with "$T/repo" 0
  contains <(codesign -d -vvv "$REAL" 2>&1) 'Has Parent Launch Constraints'
  # La de prueba la inician las pruebas, y la app del ícono no tiene ningún permiso que cuidar.
  local app said
  for app in "$TEST_APP" "$(built "$T/repo")/stage/MacCodeGuardBar.app"; do
    said=$(codesign -d -vvv "$app" 2>&1)
    [[ $said == *Identifier=* && $said != *'Launch Constraints'* ]]
  done
  plutil -lint -s "$REPO/app/launcher/parent.plist"
  plist_is "$REPO/app/launcher/parent.plist" '{"is-init-proc": true}'
}

# Si el codesign de esa Mac no conoce la opción, no se firma sin ella.
test_launcher_is_never_signed_without_the_constraint() {
  make_home
  fast_clone "$T/repo"
  script codesign 'case "$*" in *constraint*) echo "unrecognized option" >&2; exit 2 ;; esac; exec /usr/bin/codesign "$@"'
  sed -i '' "s|/usr/bin/codesign|$T/bin/codesign|" "$T/repo/install/build.zsh"
  build "$T/repo"
  built_with "$T/repo" 1
  [[ $(tail -1 "$T/repo.err") == 'No se terminó: '*launchd* ]] || same "$(<"$T/repo.err")" 'el motivo, al final'
  [[ ! -e $(built "$T/repo")/stage ]]
}

# Foundation lee preferencias de la persona, así que ni siquiera se carga.
test_launcher_only_uses_the_system_library() {
  compiled
  same "$(grep -h import "$REPO"/app/launcher/*.swift)" 'import Darwin'
  same "$($APPLE_TOOLS/otool -L "$REAL/Contents/MacOS/MacCodeGuard" | sed 1d | grep -vE '/(libSystem\.B|swift/libswift(Core|Darwin))\.dylib ' || true)" ''
}

test_real_launcher_runs_the_installed_script() {
  compiled
  contains "$REAL/Contents/MacOS/MacCodeGuard" "$INSTALLED/mac-code-guard.zsh"
  [[ $(codesign -dv "$REAL" 2>&1) == *"Identifier=$ID"$'\n'* ]]
  same "$(plutil -extract CFBundleIdentifier raw "$REAL/Contents/Info.plist")" $ID
}

test_test_launcher_cannot_pass_for_the_real_one() {
  compiled
  contains "$LAUNCHER" "$SCRIPT"
  [[ $(codesign -dv "$TEST_APP" 2>&1) == *"Identifier=$ID.test"$'\n'* ]]
  same "$(plutil -extract CFBundleIdentifier raw "$TEST_APP/Contents/Info.plist")" $ID.test
  same "$(ls -A "${TEST_APP:h}")" MacCodeGuard.app  # ni .srchash ni código
}

test_plists() {
  local agent=$REPO/launchd/launcher.plist info=$REPO/app/launcher/Info.plist
  plutil -lint -s "$agent" "$info"
  plist_is "$agent" '{"Label": "'$ID'", "RunAtLoad": true, "KeepAlive": true, "ThrottleInterval": 30,
    "ProgramArguments": ["'$INSTALLED'/MacCodeGuard.app/Contents/MacOS/MacCodeGuard"],
    "LimitLoadToSessionType": "Aqua"}'
  plist_is "$info" '{"CFBundleIdentifier": "'$ID'", "CFBundleName": "MacCodeGuard",
    "CFBundleExecutable": "MacCodeGuard", "CFBundlePackageType": "APPL", "CFBundleInfoDictionaryVersion": "6.0",
    "CFBundleIconFile": "AppIcon", "LSUIElement": true}'
}

# --- La compilación ---

test_build_leaves_repo_untouched() {
  compiled
  same "$(<"$BUILT/status-after")" "$(<"$BUILT/status-before")"
  [[ -s $BUILT/status-before ]]
}

test_build_says_what_it_does_and_where() {
  compiled
  same "$(<"$TMPDIR/launcher-log")" "Compilando MacCodeGuard.app…
Listo: el resultado está en $STAGE
Compilando MacCodeGuard.app…
Listo: el resultado está en ${STAGE:h}/test"
}

test_stage_has_everything_the_installer_copies() {
  make_home
  fast_clone "$T/repo"
  mkdir "$T/repo/src/lib/__pycache__"
  touch "$T/repo/src/lib/__pycache__/store.cpython-39.pyc" "$T/repo/launchd/.DS_Store" "$T/repo/install/state.pyc"
  mkdir -p "$(built "$T/repo")/stage"
  touch "$(built "$T/repo")/stage/de-la-anterior"
  umask 0
  FOO=x build "$T/repo"
  built_with "$T/repo" 0
  same "$(grep -vxE 'PWD|SHLVL|_' "$T/repo.tools/usr/bin/swiftc.env" | sort)" $'DEVELOPER_DIR\nHOME\nPATH'
  cd "$(built "$T/repo")"
  same "$(ls -A)" stage
  same "$(LC_ALL=C ls -A stage)" "$(print -rl -- MacCodeGuard{,Bar}.{app,srchash} VERSION install launchd src)"
  same "$(find stage -name __pycache__ -o -name .DS_Store -o -name '*.pyc' -o -perm +022)" ''  # git no muestra los tres primeros
  rm -r "$T/repo/src/lib/__pycache__" "$T/repo/launchd/.DS_Store" "$T/repo/install/state.pyc"
  local name
  for name in VERSION install launchd src; do diff -r "$T/repo/$name" stage/$name; done
  for name in launchd/{launcher,bar,update}.plist src/{mac-code-guard.zsh,check-update.zsh,lib/updates.py} \
    src/npm-guard/npm-guard.{py,zsh}; do
    [[ -s stage/$name ]] || { print -r -- "Falta $name"; return 1 }
  done
}

test_minimum_macos_is_written_once() {
  compiled
  same "$(minimum "$REAL/Contents/MacOS/MacCodeGuard")" 14.0
  same "$(plutil -extract LSMinimumSystemVersion raw "$REAL/Contents/Info.plist")" 14.0
  same "$(lipo -archs "$REAL/Contents/MacOS/MacCodeGuard")" $(uname -m)

  make_home
  fast_clone "$T/repo"
  same "$(cat "$T/repo/"{install/*.zsh,app/*/*,launchd/*} | grep -c '14\.0')" 1
  sed -i '' 's/14\.0/15.0/' "$T/repo/install/build.zsh"
  build "$T/repo"
  built_with "$T/repo" 0
  same "$(plutil -extract LSMinimumSystemVersion raw "$(built "$T/repo")/stage/MacCodeGuard.app/Contents/Info.plist")" 15.0
  [[ $(<"$T/repo.tools/usr/bin/swiftc.args") == *"-target $(uname -m)-apple-macos15.0 "* ]]
}

test_srchash_changes_only_with_the_app() {
  compiled
  make_home
  local name
  local -A hashes bar
  for name in same dates version source new-source plist parent minimum icon order-1 order-2; do fast_clone "$T/$name"; done
  find "$T/dates" -exec touch -t 202001010000 '{}' +
  print 9.9.9 > "$T/version/VERSION"
  print -r -- '// otra línea' >> "$T/source/app/launcher/main.swift"
  touch "$T/new-source/app/launcher/Otro.swift"
  sed -i '' 's/<true\/>/<false\/>/' "$T/plist/app/launcher/Info.plist"
  sed -i '' 's/is-init-proc/on-system-volume/' "$T/parent/app/launcher/parent.plist"
  sed -i '' 's/14\.0/15.0/' "$T/minimum/install/build.zsh"
  print x >> "$T/icon/app/AppIcon.icns"
  touch "$T/order-1/app/launcher/"{Zeta,alfa}.swift
  touch "$T/order-2/app/launcher/alfa.swift"
  touch "$T/order-2/app/launcher/Zeta.swift"
  for name in same dates version source new-source; do build "$T/$name" & done
  wait
  for name in plist parent minimum icon order-1; do build "$T/$name" & done
  LC_ALL=es_ES.UTF-8 build "$T/order-2" &  # en español, «alfa» va antes que «Zeta»
  wait
  for name in same dates version source new-source plist parent minimum icon order-1 order-2; do
    built_with "$T/$name" 0
    hashes[$name]=$(<"$(built "$T/$name")/stage/MacCodeGuard.srchash")
    [[ $hashes[$name] =~ '^[0-9a-f]{64}$' ]]
    bar[$name]=$(<"$(built "$T/$name")/stage/MacCodeGuardBar.srchash")
  done
  same "$hashes[same]" "$(<"$STAGE/MacCodeGuard.srchash")"
  same "$hashes[dates]" "$hashes[same]"
  same "$hashes[version]" "$hashes[same]"
  same "$hashes[order-2]" "$hashes[order-1]"
  for name in same dates version order-2; do unset "hashes[$name]"; done
  hashes[same]=$(<"$STAGE/MacCodeGuard.srchash")
  same $#hashes 8
  same ${#${(u)hashes}} 8  # todos distintos
  # La otra app no cambió. Solo la versión mínima y el ícono son de las dos.
  same "$bar[source] $bar[new-source] $bar[plist] $bar[parent]" "$bar[same] $bar[same] $bar[same] $bar[same]"
  not same "$bar[minimum]" "$bar[same]" > /dev/null
  not same "$bar[icon]" "$bar[same]" > /dev/null
}

test_failed_build_keeps_the_previous_stage() {
  make_home
  local name script
  fast_clone "$T/compiler" 'echo "main.swift:1: error" >&2; exit 1'
  fast_clone "$T/no-program" 'exit 0'
  fast_clone "$T/copy"
  rm "$T/copy/VERSION"
  fast_clone "$T/no-icon"
  rm "$T/no-icon/app/AppIcon.icns"
  fast_clone "$T/interrupted" "touch '$T/compiling'; sleep 1; $FAKE_COMPILER"
  for name in compiler no-program copy no-icon interrupted; do
    mkdir -p "$(built "$T/$name")/stage"
    print anterior > "$(built "$T/$name")/stage/marca"
  done
  for name in compiler no-program copy no-icon; do build "$T/$name" & done
  HOME="$T/interrupted.home" zsh -f "$T/interrupted/install/build.zsh" > "$T/interrupted.out" 2>&1 &
  script=$!
  repeat 100; do [[ ! -e $T/compiling ]] || break; sleep 0.05; done
  kill -TERM $script
  exits 143 wait $script
  wait
  for name in compiler no-program copy no-icon interrupted; do
    same "$name: $(ls -A "$(built "$T/$name")")" "$name: stage"
    same "$(<"$(built "$T/$name")/stage/marca")" anterior
    not grep -q Listo "$T/$name.out"
  done
  for name in compiler no-program copy no-icon; do
    built_with "$T/$name" 1
    [[ $(tail -1 "$T/$name.err") == 'No se terminó: '* ]] || same "$(<"$T/$name.err")" 'el motivo, al final'
  done
  grep -q 'main.swift:1: error' "$T/compiler.err"
}

# Con otra ruta en main.swift, la lanzadora de prueba correría la vigilancia de verdad.
test_test_launcher_needs_the_known_path() {
  make_home
  fast_clone "$T/repo"
  sed -i '' 's|Support/MacCodeGuard/|Support/Otra/|' "$T/repo/app/launcher/main.swift"
  build "$T/repo" --test-script /guion.zsh
  built_with "$T/repo" 1
  same "$(ls -A "$(built "$T/repo")")" ''
}

test_wrong_options_build_nothing() {
  make_home
  fast_clone "$T/repo"
  # rejects OPCIÓN…
  rejects() {
    build "$T/repo" "$@"
    built_with "$T/repo" 2
    same "$(wc -l < "$T/repo.err" | tr -d ' ')" 1
    [[ ! -e $(built "$T/repo") ]]
  }
  rejects --otra
  rejects --test-script
  rejects --test-script /a /b
  rejects --test-script ''
  rejects --test-script guion.zsh
  rejects --test-script '/a"; exit(0); "'
  rejects --test-script '/a\(getpid())'
  rejects --test-script $'/a\nb'
  rejects --test-script $'/a\rb'
  rejects --test-root
  rejects --test-root mac
  rejects --test-root /a --test-script /b
  rejects --test-root '/a"; exit(0); "'
}

test_missing_command_line_tools() {
  make_home
  fast_clone "$T/repo"
  rm -r "$T/repo.tools"
  build "$T/repo"
  built_with "$T/repo" 1
  grep -qF 'xcode-select --install' "$T/repo.err"
  same "$(wc -l < "$T/repo.err" | tr -d ' ')" 1
}
