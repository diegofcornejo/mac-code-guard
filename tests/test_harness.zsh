test_make_home_layout() {
  make_home
  [[ -d $T/home && -d $T/root && -d $T/bin ]]
  [[ $T == $TMPDIR/* ]]
}

test_stub_prints_output_verbatim() {
  make_home
  stub lsof $'it\'s $HOME `x`\nsegunda \\n línea'
  [[ "$("$T/bin/lsof" -i)" == $'it\'s $HOME `x`\nsegunda \\n línea' ]]
}

test_run_guard_uses_fake_home() {
  make_home
  REPO=$T/repo
  mkdir -p "$REPO/src"
  print -r -- 'print -r -- "$HOME|$MACGUARD_TEST_ROOT|$1|$2"' > "$REPO/src/mac-code-guard.zsh"
  [[ "$(run_guard --check "a b")" == "$T/home|$T|--check|a b" ]]
}

# Copia el arnés a una carpeta aparte con una sola prueba, y deja su código de salida en rc.
run_harness_with() {
  make_home
  cp "$REPO/tests/run.zsh" "$REPO/tests/lib.zsh" "$T"
  print -r -- "$2" > "$T/$1"
  rc=0
  zsh -f "$T/run.zsh" ${3-} > "$T/out" 2>&1 || rc=$?
}

test_failing_zsh_test_fails_the_run() {
  run_harness_with test_x.zsh $'test_bad() {\n  [[ a == b ]]\n  true\n}'
  (( rc == 1 ))
  grep -q 'FALLA test_bad' "$T/out"
  grep -q 'falló en test_bad, línea 1' "$T/out"
}

test_failing_python_test_fails_the_run() {
  run_harness_with test_x.py $'import unittest\nclass X(unittest.TestCase):\n    def test_bad(self): self.fail()'
  (( rc == 1 ))
}

test_unloadable_zsh_file_fails_the_run() {
  run_harness_with test_x.zsh 'test_bad() { if'
  (( rc == 1 ))
}

test_filter_without_matches_fails_the_run() {
  run_harness_with test_x.zsh 'test_ok() { true }' nada
  (( rc == 1 ))
}

test_passing_run_exits_zero() {
  run_harness_with test_x.zsh 'test_ok() { true }'
  (( rc == 0 ))
}

# Dos archivos pueden llamarse igual y tener otra extensión. all.zsh corre cada uno una sola vez.
test_whole_file_name_runs_only_that_file() {
  run_harness_with test_x.zsh 'test_ok() { true }'
  print -r -- $'import unittest\nclass X(unittest.TestCase):\n    def test_ok(self): pass' > "$T/test_x.py"
  cp "$T/test_x.zsh" "$T/test_x_y.zsh"
  # headers FILTRO: los archivos que corrió.
  headers() { zsh -f "$T/run.zsh" $1 2>&1 | grep '^== ' | LC_ALL=C sort; }
  [[ $(headers x) == $'== test_x.py\n== test_x.zsh\n== test_x_y.zsh' ]]
  [[ $(headers x.zsh) == '== test_x.zsh' ]]
  [[ $(headers x.py) == '== test_x.py' ]]
}

# all.zsh reparte un archivo grande en partes y deja el original donde estaba: otro archivo lo importa, y una prueba se lee a
# sí misma. Nada corre dos veces: ni el original, ni las pruebas de una clase que una parte importa.
test_parts_find_the_whole_file() {
  local number tests
  make_home
  tests=$T/repo/tests
  mkdir -p "$tests"
  cp "$REPO/tests/"{all,run,lib}.zsh "$tests"
  sed -i '' 's/xargs -P 8 /xargs -P 2 /' "$tests/all.zsh"  # de a dos: esta prueba ya corre junto con otras partes
  grep -q 'xargs -P 2 ' "$tests/all.zsh"
  print -r -- $'import unittest\nclass Base(unittest.TestCase):' > "$tests/test_base.py"
  print -r -- $'import unittest\nfrom test_base import Base\nclass User(unittest.TestCase):' > "$tests/test_user.py"
  for number in {1..31}; do
    print -r -- "    def test_$number(self): pass" | tee -a "$tests/test_base.py" >> "$tests/test_user.py"
    print -r -- "test_$number() { grep -q '^test_$number()' \"\$REPO/tests/test_self.zsh\" }" >> "$tests/test_self.zsh"
  done
  # Lo que comparten las partes se borra al final: lo compilado pesa cientos de MB.
  print -r -- "test_folder() { [[ -d \$MACGUARD_BUILT ]] && print -r -- \"\$MACGUARD_BUILT\" > ${(qq)T}/shared }" > "$tests/test_shared.zsh"
  /usr/bin/env -i PATH=/usr/bin:/bin HOME="$T/home" GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 git -C "$T/repo" init -q
  rc=0
  zsh -f "$tests/all.zsh" > "$T/out" 2>&1 || rc=$?
  [[ $rc == 0 && $(grep ' pruebas$' "$T/out") == \
    $'base.py: 31 de 31 pruebas\nself.zsh: 31 de 31 pruebas\nshared.zsh: 1 de 1 pruebas\nuser.py: 31 de 31 pruebas' &&
    ! -e $(<"$T/shared") ]] && return
  cat "$T/out"
  return 1
}

# Una prueba que deja un nieto en otra sesión, anota los PID y se queda esperando.
# Caduca sola a los 20 s, por si lo que falla es justo lo que debía matarla.
HANGING_TEST='
import os, subprocess, sys, time, unittest
class X(unittest.TestCase):
    def test_hang(self):
        child = subprocess.Popen(["/bin/sleep", "20"], start_new_session=True)
        ballast = b"x" * (int(os.environ.get("BALLAST_MB", 0)) << 20)
        with open(os.environ["PIDS"] + ".tmp", "w") as f: f.write(f"{os.getpid()} {child.pid}")
        os.rename(os.environ["PIDS"] + ".tmp", os.environ["PIDS"])
        time.sleep(20)
'

# Comprueba que la corrida anterior no dejó procesos ni carpetas temporales.
assert_nothing_left() {
  local pid
  local -a left
  [[ -s $PIDS ]] || return 1
  for pid in $(<"$PIDS"); do
    [[ $(ps -o stat= -p $pid) == (|Z*) ]] || return 1
  done
  left=("$T/tmp"/*(ND))
  (( $#left == 0 ))
}

prepare_hanging_run() {
  make_home
  mkdir "$T/tmp"
  export PIDS=$T/pids
  cp "$REPO/tests/run.zsh" "$REPO/tests/lib.zsh" "$T"
  print -r -- "$HANGING_TEST" > "$T/test_x.py"
}

test_time_limit_kills_the_whole_run() {
  prepare_hanging_run
  rc=0
  TMPDIR=$T/tmp MACGUARD_TEST_TIMEOUT=5 zsh -f "$T/run.zsh" > "$T/out" 2>&1 || rc=$?
  (( rc == 124 ))
  grep -q 'pasó el límite de 5 s' "$T/out"
  assert_nothing_left
}

test_memory_limit_kills_the_whole_run() {
  prepare_hanging_run
  rc=0
  TMPDIR=$T/tmp BALLAST_MB=25 MACGUARD_TEST_MAX_RSS_MB=35 MACGUARD_TEST_TIMEOUT=20 \
    zsh -f "$T/run.zsh" > "$T/out" 2>&1 || rc=$?
  (( rc == 125 ))
  grep -q 'el límite es 35 MB' "$T/out"
  assert_nothing_left
}

# Armar los módulos de Swift le toma al compilador de Apple 1.2 GB. Aquí hace de compilador el Python de la prueba.
test_swift_compiler_has_twice_the_memory_limit() {
  prepare_hanging_run
  local python=$("$PYTHON" -I -B -c 'import os; os.system(f"ps -o comm= -p {os.getpid()}")')
  sed -i '' "s|^SWIFT_COMPILER=.*|SWIFT_COMPILER='$python'|" "$T/run.zsh"
  # with_limit MB CÓDIGO SEGUNDOS: con ese límite para los demás, la corrida sale con ese código.
  with_limit() {
    rm -f "$PIDS"
    rc=0
    PATH=$T/bin:$PATH TMPDIR=$T/tmp BALLAST_MB=25 MACGUARD_TEST_MAX_RSS_MB=$1 MACGUARD_TEST_TIMEOUT=$3 \
      zsh -f "$T/run.zsh" > "$T/out" 2>&1 || rc=$?
    (( rc == $2 ))
    assert_nothing_left
  }
  with_limit 35 124 4  # lo que se le acabó fue el tiempo
  with_limit 15 125 20
  grep -q 'el límite es 30 MB' "$T/out"
  # Mientras un proceso termina, ps ya no sabe su ruta y muestra el nombre entre paréntesis.
  script ps "/bin/ps \"\$@\" | sed 's|$python|(${python:t})|'"
  with_limit 35 124 4
}

# interrupt_run SEÑAL: interrumpe una corrida en marcha y deja su código en rc.
interrupt_run() {
  prepare_hanging_run
  TMPDIR=$T/tmp MACGUARD_TEST_TIMEOUT=20 zsh -f "$T/run.zsh" > "$T/out" 2>&1 &
  local run=$!
  repeat 100; do
    [[ -s $PIDS ]] && break
    sleep 0.1
  done
  [[ -s $PIDS ]]
  kill -$1 $run
  rc=0
  wait $run || rc=$?
}

test_sigterm_kills_the_whole_run() {
  interrupt_run TERM
  (( rc == 143 ))
  assert_nothing_left
}

test_ctrl_c_kills_the_whole_run() {
  interrupt_run INT
  (( rc == 130 ))
  assert_nothing_left
}

# Lo mismo, pero con unos segundos de margen: aquí la limpieza la hace otro proceso.
# También espera a que no quede ninguna copia del arnés.
assert_nothing_left_soon() {
  repeat 50; do
    assert_nothing_left && ! ps -axo command= | grep -v grep | grep -qF "$T/run.zsh" && return 0
    sleep 0.1
  done
  return 1
}

test_sigkill_to_the_supervisor_ends_the_run() {
  interrupt_run KILL
  (( rc == 137 ))
  assert_nothing_left_soon
}

test_time_limit_works_when_the_reader_is_gone() {
  prepare_hanging_run
  TMPDIR=$T/tmp MACGUARD_TEST_TIMEOUT=5 zsh -f "$T/run.zsh" 2>&1 | head -1 > "$T/out"
  (( pipestatus[1] == 124 ))
  assert_nothing_left
}

test_memory_limit_works_when_the_reader_is_gone() {
  prepare_hanging_run
  TMPDIR=$T/tmp BALLAST_MB=25 MACGUARD_TEST_MAX_RSS_MB=35 MACGUARD_TEST_TIMEOUT=20 \
    zsh -f "$T/run.zsh" 2>&1 | head -1 > "$T/out"
  (( pipestatus[1] == 125 ))
  assert_nothing_left
}

test_nothing_runs_if_ps_is_blocked() {
  prepare_hanging_run
  print -r -- $'#!/bin/sh\nexit 1' > "$T/bin/ps"
  chmod +x "$T/bin/ps"
  rc=0
  PATH=$T/bin:$PATH TMPDIR=$T/tmp MACGUARD_TEST_TIMEOUT=3 zsh -f "$T/run.zsh" > "$T/out" 2>&1 || rc=$?
  (( rc == 1 ))
  grep -q 'ps no responde' "$T/out"
  [[ ! -e $PIDS ]]
}

# ps responde una vez más cuando la prueba ya está en marcha, y desde ahí no imprime nada.
test_run_is_killed_if_ps_stops_working() {
  prepare_hanging_run
  print -r -- '#!/bin/sh
if [ -e "$PIDS" ]; then
  [ -e "$PIDS.seen" ] && exit
  touch "$PIDS.seen"
fi
exec /bin/ps "$@"' > "$T/bin/ps"
  chmod +x "$T/bin/ps"
  rc=0
  PATH=$T/bin:$PATH TMPDIR=$T/tmp MACGUARD_TEST_TIMEOUT=10 zsh -f "$T/run.zsh" > "$T/out" 2>&1 || rc=$?
  (( rc == 1 ))
  grep -q 'ps dejó de responder' "$T/out"
  assert_nothing_left
}

test_finished_run_leaves_no_harness_process() {
  prepare_hanging_run
  print -r -- 'test_ok() { print $$ > "$PIDS" }' > "$T/test_x.zsh"
  rm "$T/test_x.py"
  TMPDIR=$T/tmp zsh -f "$T/run.zsh" > "$T/out" 2>&1
  assert_nothing_left_soon
}

test_background_leftovers_are_killed_when_the_run_ends() {
  make_home
  mkdir "$T/tmp"
  export PIDS=$T/pids
  cp "$REPO/tests/run.zsh" "$REPO/tests/lib.zsh" "$T"
  print -r -- 'test_ok() { sleep 20 >/dev/null 2>&1 & print $! > "$PIDS" }' > "$T/test_x.zsh"
  TMPDIR=$T/tmp zsh -f "$T/run.zsh" > "$T/out" 2>&1
  assert_nothing_left
}
