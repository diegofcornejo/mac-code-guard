# El archivo COMMIT que deja build.zsh: de qué código del clon salió lo que compiló. git es el de verdad, sobre repositorios
# inventados. El compilador es simulado.

source "$REPO/tests/build.zsh"

# committed CARPETA [CÓDIGO]: un clon de fast_clone, con todo en un commit.
committed() {
  fast_clone "$@"
  mkdir "$1/docs"
  print x > "$1/docs/x.md"
  repo "$1" init -q -b main
  repo "$1" config gc.auto 0
  repo "$1" config maintenance.auto false
  repo "$1" add -A
  repo "$1" commit -qm todo
}

# commit_is CLON [MARCA]: compiló, y dejó el commit del clon con esa marca, en una línea y nada más.
commit_is() {
  local file="$(built "$1")/stage/COMMIT"
  built_with "$1" 0
  [[ -f $file ]] || { print -r -- "${1:t} no tiene COMMIT"; return 1; }
  print -r -- "$(repo "$1" rev-parse HEAD)${2-}" | cmp - "$file"
  same "$(/usr/bin/stat -f %Sp "$file")" '-rw-r--r--'
  same "$(<"$1.err")" ''
}

# no_commit CLON: compiló igual y sin decir nada, pero no dejó el archivo.
no_commit() {
  local stage="$(built "$1")/stage"
  built_with "$1" 0
  same "${1:t}: $(<"$1.err")" "${1:t}: "
  [[ -s $stage/VERSION && -x $stage/MacCodeGuard.app/Contents/MacOS/MacCodeGuard ]]
  [[ ! -e $stage/COMMIT && ! -L $stage/COMMIT ]] || { print -r -- "${1:t} tiene COMMIT: $(<"$stage/COMMIT")"; return 1; }
}

# all_photos CARPETA: cada archivo con su fecha, también los de git.
all_photos() { (cd "$1" && find . -exec /usr/bin/stat -f '%N %z %m %c %i' '{}' + | sort); }

test_commit_of_a_clean_clone() {
  make_home
  committed "$T/clean"
  committed "$T/other"
  repo "$T/other" commit -q --allow-empty -m otro
  # git correría este programa para saber qué cambió.
  print -rl -- '#!/bin/sh' "touch '$T/fsmonitor'" > "$T/monitor"
  chmod +x "$T/monitor"
  repo "$T/clean" config core.fsmonitor "$T/monitor"
  # Esto no esconde ningún cambio.
  repo "$T/clean" config lfs.repositoryformatversion 0
  print -l '# un comentario' '' '  # otro' > "$T/clean/.git/info/attributes"
  : > "$T/other/.git/info/attributes"
  # Lo que sigue no se instala: no es un cambio.
  print x > "$T/clean/notas.txt"
  touch "$T/clean/src/.DS_Store"
  mkdir "$T/clean/src/lib/__pycache__"
  touch "$T/clean/src/lib/__pycache__/store.cpython-39.pyc" "$T/clean/src/suelto.pyc"  # git ignora el primero y no el otro
  touch "$T/clean/VERSION"  # con otra fecha y lo mismo adentro. git anotaría en el clon que ya lo miró
  local before=$(all_photos "$T/clean")
  GIT_DIR=$T/other/.git EPOCHREALTIME=x build "$T/clean"
  commit_is "$T/clean"
  same "$(all_photos "$T/clean")" "$before"
  [[ ! -e $T/fsmonitor ]]
  repo "$T/other" worktree add -q "$T/tree"  # ahí .git es un archivo
  build "$T/tree"
  commit_is "$T/tree"
}

test_commit_of_a_clone_with_changes() {
  make_home
  local change name
  local -A changes=(
    edited 'print x >> src/lib/checks.zsh'
    outside 'print x >> docs/x.md'  # git lo sigue, aunque no se instale
    staged 'print x >> VERSION; repo . add VERSION'
    deleted 'rm src/shell.zsh'
    mode 'chmod +x src/shell.zsh'
    new-src 'print x > src/lib/otro.zsh'
    new-install 'print x > install/otro.zsh'
    new-launchd 'mkdir launchd/x; print x > launchd/x/y'
    new-app 'print "// x" > app/bar/Otro.swift'
    hidden 'print x > src/otro.zsh; repo . config status.showUntrackedFiles no'
    ignored 'print "*.raro" > .git/info/exclude; print x > src/lib/a.raro'
    ignored-folder 'print raro/ > .git/info/exclude; mkdir install/raro; print x > install/raro/x'
    ignored-app 'print Otro.swift > .git/info/exclude; print "// x" > app/bar/Otro.swift'  # se compilaría
  )
  for name change in "${(@kv)changes}"; do
    committed "$T/$name"
    (cd "$T/$name" && eval "$change")
  done
  for name in ${(k)changes}; do
    build "$T/$name" &
    (( ${#jobstates} < 4 )) || wait
  done
  wait
  for name in ${(k)changes}; do commit_is "$T/$name" -dirty; done
}

# Sin saberlo no hay archivo, y nunca parece un clon sin cambios.
test_build_without_a_commit() {
  make_home
  local name
  # Una carpeta que se bajó sin git, sola y dentro de otro repositorio.
  fast_clone "$T/no-repo"
  repo "$T" init -q "$T/outer"
  repo "$T/outer" commit -q --allow-empty -m otro
  fast_clone "$T/outer/inside"
  mkdir "$T/outer/damaged"
  fast_clone "$T/outer/damaged"
  mkdir "$T/outer/damaged/.git"  # aquí git sigue buscando en las carpetas de arriba
  # Un repositorio donde git falla: sin ningún commit, y con el commit sano y sin saber qué cambió.
  fast_clone "$T/no-commits"
  repo "$T/no-commits" init -q
  committed "$T/bad-index"
  print x > "$T/bad-index/.git/index"
  repo "$T/bad-index" rev-parse -q --verify HEAD > /dev/null
  # Una Mac sin git.
  committed "$T/no-git"
  sed -i '' 's/run git /run git-que-no-existe /' "$T/no-git/src/lib/git.zsh"
  repo "$T/no-git" commit -qam 'sin git'
  not cmp -s "$REPO/src/lib/git.zsh" "$T/no-git/src/lib/git.zsh"
  # Como root, git correría lo que diga la configuración de la persona.
  committed "$T/as-root"
  sed -i '' 's/(( EUID ))/(( 0 ))/' "$T/as-root/install/build.zsh"
  repo "$T/as-root" commit -qam 'como root'
  not cmp -s "$REPO/install/build.zsh" "$T/as-root/install/build.zsh"
  for name in no-repo outer/inside outer/damaged; do build "$T/$name" & done
  wait
  for name in no-commits bad-index no-git as-root; do build "$T/$name" & done
  wait
  for name in no-repo outer/inside outer/damaged no-commits bad-index no-git as-root; do no_commit "$T/$name"; done
}

# marker NOMBRE [ORDEN]: un programa que deja $T/NOMBRE.ran, para que se sepa que corrió. Sin ORDEN, no cambia lo que recibe.
marker() {
  print -rl -- '#!/bin/sh' "touch '$T/$1.ran'" "${2-exec cat}" > "$T/$1.program"
  chmod +x "$T/$1.program"
}

# with_filter CARPETA CLAVE VALOR [OPCIÓN…]: sus archivos pasan por el filtro x, y pone eso en su configuración.
with_filter() {
  print '* filter=x' > "$1/.gitattributes"
  repo "$1" add .gitattributes
  repo "$1" commit -qm filtro
  repo "$1" config "${@[4,-1]}" "$2" "$3"
  touch -t 202001010000 "$1/"*(.)  # con otra fecha, git los lee otra vez
}

# with_submodule CLON: con otro repositorio en docs/sub, que ya está en el commit.
with_submodule() {
  mkdir "$1/docs/sub"
  repo "$1/docs/sub" init -q
  print x > "$1/docs/sub/x"
  repo "$1/docs/sub" add -A
  repo "$1/docs/sub" commit -qm sub
  repo "$1" add docs/sub 2>/dev/null
  repo "$1" commit -qm sub
}

# without_tree CLON PROGRAMA: un clon parcial, al que le falta la lista de archivos de HEAD. git se la pide a «origin» con ese ssh.
without_tree() {
  local tree=$(repo "$1" rev-parse 'HEAD^{tree}')
  rm -f "$1/.git/objects/$tree[1,2]/$tree[3,-1]"
  repo "$1" config remote.origin.url ssh://git@127.0.0.1/x
  repo "$1" config remote.origin.promisor true
  repo "$1" config core.sshCommand "$2"
}

# Preguntar por el commit no corre nada que diga el clon. Los programas que puso la persona en su propia configuración sí.
test_commit_runs_nothing_of_the_clone() {
  make_home
  local name
  local -a names=(clean process included worktree submodule partial)
  for name in $names own; do
    marker $name
    committed "$T/$name"
  done
  marker partial 'exit 1'  # hace de ssh, y git esperaría su respuesta
  with_filter "$T/clean" filter.x.clean "$T/clean.program"
  with_filter "$T/process" filter.x.process "$T/process.program"
  print -l '[Filter "x"]' "Clean = $T/included.program" > "$T/filters"
  with_filter "$T/included" include.path "$T/filters"
  repo "$T/worktree" config extensions.worktreeConfig true
  with_filter "$T/worktree" filter.x.clean "$T/worktree.program" --worktree
  with_submodule "$T/submodule"
  with_filter "$T/submodule/docs/sub" filter.x.clean "$T/submodule.program"
  without_tree "$T/partial" "$T/partial.program"
  with_filter "$T/own" core.bare false
  mkdir "$T/own.home"
  print -l '[filter "x"]' "clean = $T/own.program" '[lfs "extension.x"]' 'clean = cat' \
    '[core]' "attributesFile = $T/own.attributes" > "$T/own.home/.gitconfig"
  print '*.md text' > "$T/own.attributes"
  for name in $names own; do
    build "$T/$name" &
    (( ${#jobstates} < 4 )) || wait
  done
  wait
  for name in $names; do
    [[ ! -e $T/$name.ran ]] || { print -r -- "Corrió el programa de $name"; return 1; }
    no_commit "$T/$name"
    repo "$T/$name" status > /dev/null 2>&1 || true
    [[ -e $T/$name.ran ]] || { print -r -- "El programa de $name nunca corre: no prueba nada"; return 1; }
  done
  commit_is "$T/own"
  [[ -e $T/own.ran ]]
}

# A un clon parcial le puede faltar algo. git lo sacaría del archivo que diga el clon, anotaría una referencia nueva y correría
# los programas del clon que esperan ese cambio.
test_commit_of_a_partial_clone_with_a_bundle() {
  make_home
  local name
  local -a names=(hook configured older older-ssh)
  for name in $names; do
    marker $name
    committed "$T/$name"
  done
  for name in older older-ssh; do  # un git más viejo no conoce esa variable
    sed -i '' 's/GIT_NO_LAZY_FETCH=1/OTRA=1/' "$T/$name/src/lib/git.zsh"
    not cmp -s "$REPO/src/lib/git.zsh" "$T/$name/src/lib/git.zsh"
    repo "$T/$name" commit -qam 'git más viejo'
  done
  for name in hook configured older; do
    repo "$T/$name" bundle create -q "$T/$name.bundle" main
    repo "$T/$name" config fetch.bundleURI "$T/$name.bundle"
    without_tree "$T/$name" /usr/bin/false
  done
  marker older-ssh 'exit 1'
  without_tree "$T/older-ssh" "$T/older-ssh.program"  # sin el archivo, git se lo pediría a «origin»
  for name in hook older; do
    mkdir -p "$T/$name/.git/hooks"
    cp "$T/$name.program" "$T/$name/.git/hooks/reference-transaction"
  done
  repo "$T/configured" config hook.x.event reference-transaction
  repo "$T/configured" config hook.x.command "$T/configured.program"
  for name in $names; do build "$T/$name" & done
  wait
  for name in $names; do
    [[ ! -e $T/$name.ran ]] || { print -r -- "Corrió el programa de $name"; return 1; }
  done
  for name in hook configured; do
    no_commit "$T/$name"
    same "$(repo "$T/$name" for-each-ref --format='%(refname)')" refs/heads/main
  done
  [[ -n $(repo "$T/older" for-each-ref refs/bundles) ]]  # ese git sí la anota, pero sin correr nada
  for name in hook configured; do
    repo "$T/$name" status > /dev/null 2>&1 || true
    [[ -e $T/$name.ran ]] || { print -r -- "El programa de $name nunca corre: no prueba nada"; return 1; }
  done
}

# git puede no mostrar un cambio. Entonces no se sabe de qué commit es, y nunca parece un clon sin cambios.
test_changes_that_git_does_not_show() {
  make_home
  local name edit='print x >> src/shell.zsh' same_size='print -n x | dd of=src/shell.zsh conv=notrunc 2>/dev/null'
  local old='touch -t 202001010000 src/shell.zsh; repo . status > /dev/null; sleep 1.1' again='touch -t 202001010000 src/shell.zsh'
  # Con ese atributo, git no cuenta los fines de línea.
  local rule='src/shell.zsh text' other_ends="sed -i '' 's/\$/"$'\r'"/' src/shell.zsh; repo . add src/shell.zsh 2>/dev/null"
  local -A unknown=(
    attributes "print '$rule' > .git/info/attributes; $other_ends"
    attributes-file "print '$rule' > '$T/rules'; repo . config core.attributesFile '$T/rules'; $other_ends"
    skipped "repo . update-index --skip-worktree src/shell.zsh; $edit"
    assumed "repo . update-index --assume-unchanged src/shell.zsh; $edit"
    elsewhere "cp -R . '$T/copy'; repo . config core.worktree '$T/copy'; $edit"
    submodule 'with_submodule .; repo . config diff.ignoreSubmodules all; print x >> docs/sub/x'
    git-folder 'mkdir src/lib/.git; print x > src/lib/.git/x'
    # El git-lfs de la persona corre los programas que digan estas.
    lfs-extension 'repo . config lfs.extension.x.clean cat'
    lfs-transfer 'repo . config extensions.worktreeConfig true; repo . config --worktree lfs.customtransfer.x.path cat'
  )
  local -A changed=(
    replaced "$edit; repo . commit -qam otro; repo . replace HEAD~1 HEAD; repo . update-ref HEAD HEAD~1"
    size-and-date "$old; repo . config core.checkStat minimal; $same_size; $again"
    no-ctime "$old; repo . config core.trustctime false; $same_size; $again"
  )
  for name in ${(k)unknown} ${(k)changed}; do
    committed "$T/$name"
    (cd "$T/$name" && eval "${unknown[$name]-}${changed[$name]-}")
    same "$name: $(repo "$T/$name" --no-optional-locks status --porcelain)" "$name: "
  done
  repo "$T/attributes" worktree add -q "$T/tree"  # ahí .git es un archivo, y los atributos son los del otro
  unknown[tree]=
  for name in ${(k)unknown} ${(k)changed}; do
    build "$T/$name" &
    (( ${#jobstates} < 4 )) || wait
  done
  wait
  for name in ${(k)unknown}; do no_commit "$T/$name"; done
  for name in ${(k)changed}; do commit_is "$T/$name" -dirty; done
}

# git no puede dejar la compilación esperando, ni quedarse corriendo.
test_build_with_a_git_that_never_ends() {
  make_home
  committed "$T/slow"
  sed -i '' 's/^GIT_LIMIT=30 /GIT_LIMIT=1 /' "$T/slow/install/build.zsh"
  repo "$T/slow" commit -qam 'menos tiempo'
  not cmp -s "$REPO/install/build.zsh" "$T/slow/install/build.zsh"
  script git "echo \$\$ > '$T/git.pid'; exec sleep 100"
  local start=$SECONDS
  MACGUARD_TEST_ROOT=$T build "$T/slow"
  (( SECONDS - start < 45 )) || { print -r -- "Tardó $(( SECONDS - start )) s"; return 1; }  # con la Mac ocupada, tarda más de 1
  no_commit "$T/slow"
  not kill -0 $(<"$T/git.pid") 2>/dev/null
}

# Con un Ctrl-C mientras git no contesta, termina pronto, git también, y queda lo que se compiló antes.
test_ctrl_c_while_git_does_not_answer() {
  make_home
  committed "$T/slow"
  local stage="$(built "$T/slow")/stage"
  mkdir -p "$stage"
  print anterior > "$stage/marca"
  script git "echo \$\$ > '$T/git.pid.new'; mv '$T/git.pid.new' '$T/git.pid'; exec sleep 100"
  # En su propio grupo, como en una Terminal: ahí el Ctrl-C les llega a todos los del grupo.
  "$PYTHON" -I -B -c '
import os, signal, subprocess, sys, time

def wait_for(what, done, limit):
    deadline = time.monotonic() + limit
    while not done():
        if time.monotonic() > deadline: sys.exit(f"{what} en {limit} s")
        time.sleep(0.05)

def is_over(pid):
    try: os.kill(pid, 0)
    except ProcessLookupError: return True

script, home, mac = sys.argv[1:]
run = subprocess.Popen(
    ["/bin/zsh", "-f", script], env=dict(os.environ, HOME=home, MACGUARD_TEST_ROOT=mac), start_new_session=True,
    preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
try:
    wait_for("git no empezó", lambda: os.path.exists(mac + "/git.pid"), 20)
    os.killpg(run.pid, signal.SIGINT)
    wait_for("build.zsh no terminó", lambda: run.poll() is not None, 8)
    if run.returncode != 130: sys.exit(f"build.zsh salió con {run.returncode}")
    with open(mac + "/git.pid") as file: git = int(file.read())
    wait_for("git no terminó", lambda: is_over(git), 8)
finally:
    if run.poll() is None: os.killpg(run.pid, signal.SIGKILL)' "$T/slow/install/build.zsh" "$T/slow.home" "$T"
  same "$(cd "$(built "$T/slow")" && find . | sort)" $'.\n./stage\n./stage/marca'
  same "$(<"$stage/marca")" anterior
}

# Si el clon cambia mientras se compila, lo compilado no es de un commit ni del otro.
test_clone_that_changes_during_the_build() {
  make_home
  local name
  committed "$T/edited" "$FAKE_COMPILER; echo x >> '$T/edited/src/shell.zsh'"
  committed "$T/moved" "$FAKE_COMPILER; unset DEVELOPER_DIR; cd '$T/moved' && git -c user.name=x -c user.email=x@x commit -q --allow-empty -m otro"
  for name in edited moved; do build "$T/$name" & done
  wait
  for name in edited moved; do no_commit "$T/$name"; done
}

test_test_build_has_no_commit() {
  make_home
  committed "$T/repo"
  build "$T/repo" --test-root "$T/mac"
  built_with "$T/repo" 0
  same "$(ls -A "$(built "$T/repo")/test")" MacCodeGuardBar.app
}
