# Pruebas de install/check-prereqs.zsh, y de la instalación completa con todos sus pasos. launchd, Ajustes, Finder y
# GitHub son simulados.

source "$REPO/tests/install.zsh"

# ready: una Mac donde se puede instalar, y el repositorio publicado con su clon en ~/clon.
ready() {
  mac
  session
  rm "$T/overrides.zsh"
  stub sw_vers 15.2
  stub id 'staff admin everyone'
  local tools=$SYSTEM/Library/Developer/CommandLineTools
  mkdir -p "$tools/SDKs/MacOSX.sdk"
  ln -s /usr/bin/true "$tools/usr/bin/swiftc"
  ORIGIN=$T/origin CLONE=$T/home/clon
  mkdir -p "$ORIGIN/install" "$T/home/"{Desktop,Documents,Downloads,Library/Mobile\ Documents}
  print 1.2.3 > "$ORIGIN/VERSION"
  cp "$REPO/install/build.zsh" "$ORIGIN/install"
  repo "$ORIGIN" init -q -b main
  repo "$ORIGIN" add -A
  repo "$ORIGIN" commit -qm 1.2.3
  repo "$T" clone -q "$ORIGIN" "$CLONE"
}

prereqs() {
  person "$REPO/install/check-prereqs.zsh" --clone "${1:-$CLONE}"
  same "$(cd "$T/tmp" && print -rl -- *(DN) | grep -v '^xcrun_db')" ''
}

test_prereqs_all_well() {
  ready
  local before=$(snapshot "$CLONE")
  prereqs
  exits 0
  says 'Bien: macOS 15.2.' 'Bien: están las Command Line Tools' "Bien: el clon es «$CLONE», con la versión 1.2.3." \
    "Nota: viene de $ORIGIN" 'Bien: el clon es la última versión publicada.' 'Todo listo para instalar.'
  lacks Mal: Ojo:
  same "$(snapshot "$CLONE")" "$before"
  same "$(<"$T/asked")" ''
}

test_prereqs_reject_clone_in_documents() {
  ready
  local place
  for place in Documents Desktop Downloads 'Library/Mobile Documents/com~apple~CloudDocs'; do
    mkdir -p "$T/home/$place/proyectos"
    mv "$CLONE" "$T/home/$place/proyectos/clon"
    prereqs "$T/home/$place/proyectos/clon"
    exits 1
    says 'Mal: el clon está en' 'Muévelo' "el clon es «$T/home/$place/proyectos/clon»" "viene de $ORIGIN" 'Todavía no se puede instalar.'
    prereqs "$T/home/${(U)place}/proyectos/clon"  # macOS no distingue mayúsculas
    exits 1
    says 'Mal: el clon está en'
    ln -sfn "$T/home/$place/proyectos" "$T/home/enlace"
    prereqs "$T/home/enlace/clon"
    exits 1
    says 'Mal: el clon está en'
    mv "$T/home/$place/proyectos/clon" "$CLONE"
  done
  # La carpeta Documentos puede ser un enlace a otra.
  rmdir "$T/home/Documents/proyectos" "$T/home/Documents"
  mkdir "$T/home/nube"
  ln -s "$T/home/nube" "$T/home/Documents"
  mv "$CLONE" "$T/home/nube/clon"
  prereqs "$T/home/nube/clon"
  exits 1
  says 'está en Documentos'
  mv "$T/home/nube/clon" "$T/home/Documentos míos"  # se llama parecido, pero es otra
  prereqs "$T/home/Documentos míos"
  exits 0
}

test_prereqs_reject_clone_in_our_folders() {
  ready
  local place
  for place in "$DATA" "$INSTALLED"; do
    mkdir -p "$place"
    mv "$CLONE" "$place/clon"
    prereqs "$place/clon"
    exits 1
    says 'borra o reemplaza'
    mv "$place/clon" "$CLONE"
  done
}

test_prereqs_show_everything_missing() {
  ready
  stub sw_vers 13.7.8
  stub id 'staff everyone'
  rm "$SYSTEM/Library/Developer/CommandLineTools/usr/bin/swiftc"
  mv "$CLONE" "$T/home/Documents/clon"
  prereqs "$T/home/Documents/clon"
  exits 1
  says 'Mal: esta Mac tiene macOS 13.7.8' "$(sed -n 's/^MIN_MACOS=\([0-9.]*\).*/\1/p' "$REPO/install/build.zsh") o más nueva" \
    'xcode-select --install' 'Mal: el clon está en Documentos' 'no es administrador'
}

test_prereqs_versions_of_macos() {
  ready
  local version code
  for version code in 14.0 0 14 0 14.1.2 0 26.0 0 27.3 0 13.99 1 9.9 1 '' 1 hola 1; do
    stub sw_vers "$version"
    prereqs
    exits $code
  done
  # Si un día hace falta otra, solo cambia build.zsh.
  mkdir "$T/otro"
  cp -R "$REPO/install" "$REPO/src" "$T/otro"
  sed -i '' 's/^MIN_MACOS=14.0/MIN_MACOS=14.2/' "$T/otro/install/build.zsh"
  for version code in 14.1 1 14 1 14.2 0 14.10 0 15.0 0; do
    stub sw_vers "$version"
    person "$T/otro/install/check-prereqs.zsh" --clone "$CLONE"
    exits $code
  done
}

test_prereqs_tools() {
  ready
  local tools=$SYSTEM/Library/Developer/CommandLineTools
  old_python
  prereqs
  exits 1
  says 'es muy viejo'
  rm "$tools/usr/bin/python3"
  prereqs
  exits 1
  says 'xcode-select --install' "no se revisó «$CLONE»"
}

test_prereqs_other_shell_is_only_a_note() {
  ready
  CODE=0
  OUT=$(env -i HOME="$T/home" PATH="$T/bin:/usr/bin:/bin" SHELL=/bin/bash TMPDIR="$T/tmp" MACGUARD_TEST_ROOT="$T" \
    PYTHON="$PYTHON" /bin/zsh -f "$REPO/install/check-prereqs.zsh" --clone "$CLONE" 2>&1) || CODE=$?
  exits 0
  says 'Nota: tu Terminal usa bash' 'solo cargan en zsh'
}

# Se puede instalar, pero hay que mirar antes: sale con 3.
test_prereqs_clone_that_is_not_the_published_version() {
  ready
  print x > "$CLONE/nuevo"
  prereqs
  exits 3
  says 'Ojo: hay archivos cambiados' 'Se puede instalar, pero'
  rm "$CLONE/nuevo"
  # Lo que git no muestra también se instalaría. build.zsh quita los de Python y los de Finder.
  mkdir -p "$CLONE/src/lib/__pycache__" "$CLONE/docs"
  print -l .DS_Store '__pycache__/' '*.pyc' '*.raro' 'año' > "$CLONE/.git/info/exclude"
  touch "$CLONE/"{src,install}/.DS_Store "$CLONE/src/lib/__pycache__/a.pyc" "$CLONE/src/lib/b.pyc" "$CLONE/docs/a.raro"
  prereqs
  exits 0
  local ignored
  for ignored in src/lib/a.raro install/a.raro launchd/a.raro src/año app/launcher/a.raro; do
    mkdir -p "$CLONE/launchd" "$CLONE/app/launcher"
    touch "$CLONE/$ignored"
    prereqs
    exits 3
    says 'Ojo: hay archivos cambiados' 'git status --ignored'
    rm "$CLONE/$ignored"
  done
  repo "$CLONE" commit -q --allow-empty -m mío
  prereqs
  exits 3
  says 'Ojo: el clon no es la última versión publicada'
  repo "$CLONE" reset -q --hard HEAD~1
  prereqs
  exits 0
  repo "$ORIGIN" commit -q --allow-empty -m otra
  prereqs
  exits 3
  says 'no es la última versión publicada'
  repo "$ORIGIN" branch -m main otra
  prereqs
  exits 3
  says 'no tiene la rama main'
  mv "$ORIGIN" "$T/lejos"
  prereqs
  exits 3
  says 'no se pudo preguntar cuál es la versión publicada'
  repo "$CLONE" remote remove origin
  prereqs
  exits 3
  says 'no tiene «origin»'
}

# Si git puede no mostrar un cambio, o al preguntarle correría un programa del clon, no se dice que está limpio.
test_prereqs_clone_with_changes_that_git_may_not_show() {
  ready
  local name edit='print x >> install/build.zsh'
  print -rl -- '#!/bin/sh' "touch '$T/ran'" 'exec cat' > "$T/program"
  chmod +x "$T/program"
  mkdir "$ORIGIN/src"
  print x > "$ORIGIN/src/a.zsh"
  print '* filter=x' > "$ORIGIN/.gitattributes"
  repo "$ORIGIN" add -A
  repo "$ORIGIN" commit -qm otra
  rm -rf "$CLONE"
  local -A changes=(
    skipped "repo . update-index --skip-worktree install/build.zsh; $edit"
    assumed "repo . update-index --assume-unchanged install/build.zsh; $edit"
    elsewhere "cp -R . '$T/copy'; repo . config core.worktree '$T/copy'; $edit"
    filter "repo . config filter.x.clean '$T/program'; touch -t 202001010000 VERSION"
    attributes "print '* text' > .git/info/attributes"
    git-folder 'mkdir src/.git; print x > src/.git/x'
    lfs 'repo . config lfs.extension.x.clean cat'
  )
  for name in ${(k)changes}; do
    repo "$T" clone -q "$ORIGIN" "$CLONE"
    (cd "$CLONE" && eval "$changes[$name]")
    prereqs
    print -r -- "$name"
    exits 3
    says 'Ojo: no se pudo saber si el clon es la versión publicada: git puede no mostrar un cambio. Clona' \
      'Se puede instalar, pero'
    lacks 'es la última versión publicada.' inesperado
    [[ ! -e $T/ran ]]
    rm -rf "$CLONE"
  done
  # Un archivo nuevo, con un clon que pide no mostrarlos.
  repo "$T" clone -q "$ORIGIN" "$CLONE"
  repo "$CLONE" config status.showUntrackedFiles no
  print x > "$CLONE/src/otro.zsh"
  prereqs
  exits 3
  says 'Ojo: hay archivos cambiados'
  rm "$CLONE/src/otro.zsh"
  prereqs
  exits 0
}

# Solo la última pregunta sale a la red, y es la única que corre un ssh.
test_prereqs_only_ls_remote_runs_ssh() {
  ready
  script ssh "echo \"\$@\" >> '$T/ssh.args'; exit 255"
  repo "$CLONE" remote set-url origin ssh://git@127.0.0.1/x.git
  prereqs
  exits 3
  says 'no se pudo preguntar cuál es la versión publicada'
  [[ $(<"$T/ssh.args") == *git-upload-pack* ]]
  rm "$T/ssh.args"
  # A un clon parcial le puede faltar la lista de archivos de HEAD, y git se la pide a «origin».
  repo "$CLONE" config remote.origin.promisor true
  local tree=$(repo "$CLONE" rev-parse 'HEAD^{tree}')
  [[ -e $CLONE/.git/objects/$tree[1,2]/$tree[3,-1] ]]
  rm -f "$CLONE/.git/objects/$tree[1,2]/$tree[3,-1]"
  prereqs
  exits 3
  says 'no se pudo saber si el clon es la versión publicada'
  [[ ! -e $T/ssh.args ]]
}

test_prereqs_clone_that_cannot_be_used() {
  ready
  mkdir "$T/home/vacía"
  prereqs "$T/home/vacía"
  exits 1
  says 'Mal: «'
  prereqs "$T/home"  # de un repositorio que está más adentro no
  exits 1
  print hola > "$CLONE/VERSION"
  prereqs
  exits 1
  says 'no es una copia de mac-code-guard'
  repo "$CLONE" checkout -q VERSION
  rm "$CLONE/install/build.zsh"
  prereqs
  exits 1
}

# La dirección puede tener una contraseña: nunca sale, ni siquiera cuando git se queja de ella.
test_prereqs_never_show_a_password() {
  ready
  script ssh 'echo "Permission denied (publickey). secreto" >&2; exit 255'
  local address shown
  for address shown in \
    'https://usuario:secreto@127.0.0.1:1/a/b.git' 'https://127.0.0.1:1/a/b.git' \
    'https://secreto@127.0.0.1:1/a@b/c.git' 'https://127.0.0.1:1/a@b/c.git' \
    'https://u:se@secreto@127.0.0.1:1/c.git' 'https://127.0.0.1:1/c.git' \
    'https://127.0.0.1:1/c.git?token=secreto' 'https://127.0.0.1:1/c.git' \
    'https://127.0.0.1:1#@secreto/c.git' 'https://127.0.0.1:1' \
    'git@github.invalid:diego/x.git' 'github.invalid:diego/x.git' \
    'ssh://secreto@github.invalid/x.git' 'ssh://github.invalid/x.git'
  do
    repo "$CLONE" remote set-url origin "$address"
    prereqs
    exits 3
    says "viene de $shown"$'\n' 'no se pudo preguntar'
    lacks secreto
  done
}

test_prereqs_wrong_use() {
  ready
  local -a args
  for args in '' --clone '--clone clon' '--clone /no/existe' "--otra $CLONE" "--clone $CLONE x"; do
    person "$REPO/install/check-prereqs.zsh" ${=args}
    exits 2
    says 'Uso: zsh'
  done
}

# El motivo no trae punto, porque también va en una línea del menú, y lo que hay que hacer sí.
test_prereqs_each_reason_is_two_sentences() {
  mac
  local REASON said LIB=$REPO/src/lib
  local -a names=(${(f)"$("$PYTHON" -I -B -c 'import sys; sys.path.insert(0, sys.argv[1]); from updates import REASONS
for name, (reason, action) in REASONS.items(): print(name, reason, action, sep="|")' "$LIB")"})
  local -a fields
  (( $#names ))
  eval "$(sed -n '/^reason() {/,/^}/p' "$REPO/install/check-prereqs.zsh")"
  for said in $names; do
    fields=("${(@s:|:)said}") REASON=$fields[1]
    same "$(reason)" "$fields[2]. $fields[3]"
    [[ $(reason) == *[^.]. && $(reason) != *..* ]] || { print -r -- "Los puntos: $(reason)"; return 1; }
  done
  REASON=otro
  same "$(reason)" 'algo falló con git.'
}

# git no puede quedarse esperando: aquí, el servidor nunca contesta.
test_prereqs_git_that_never_ends() {
  ready
  repo "$CLONE" remote set-url origin ssh://github.invalid/x.git
  script ssh "echo \$\$ > '$T/ssh.pid'; exec sleep 100"
  sed 's/^LIMIT=30/LIMIT=2/' "$REPO/install/check-prereqs.zsh" > "$T/x"
  not cmp -s "$T/x" "$REPO/install/check-prereqs.zsh"
  cp -R "$REPO/install" "$REPO/src" "$T"
  mv "$T/x" "$T/install/check-prereqs.zsh"
  person "$T/install/check-prereqs.zsh" --clone "$CLONE"
  exits 3
  says 'tardó demasiado'
  not kill -0 $(<"$T/ssh.pid") 2>/dev/null
}

# --- Todo junto ---

# Instalar, actualizar y desinstalar no escribe nada en el clon.
test_repo_untouched_after_full_install() {
  ready
  rm -rf "$ORIGIN" "$CLONE"
  fast_clone "$ORIGIN"
  repo "$ORIGIN" init -q -b main
  repo "$ORIGIN" add -A
  repo "$ORIGIN" commit -qm todo
  repo "$T" clone -q "$ORIGIN" "$CLONE"
  local before=$(snapshot "$CLONE") times
  STAGE=$T/home/Library/Caches/mac-code-guard-build/stage
  # En la Mac simulada, el compilador lo busca check-prereqs.zsh en un lugar y build.zsh en otro.
  for times in LAUNCHER=replaced LAUNCHER=kept; do
    person "$CLONE/install/check-prereqs.zsh" --clone "$CLONE"
    exits 0
    person "$CLONE/install/build.zsh"
    exits 0
    install_root
    exits 0
    says $times
    same "$(<"$INSTALLED/COMMIT")" "$(repo "$CLONE" rev-parse HEAD)"
    person "$INSTALLED/mac-code-guard.zsh" --version
    same "$OUT" "$(<"$CLONE/VERSION") ($(repo "$CLONE" rev-parse --short=7 HEAD))"
    person "$CLONE/install/setup-user.zsh" --clone "$CLONE"
    exits 0
    person "$CLONE/install/start.zsh"
    exits 0
    # La vigilancia de aquí es simulada y no guarda la línea base. Actualizar conserva la que ya estaba.
    if [[ $times == LAUNCHER=replaced ]]; then
      says 'falta terminar la instalación'
      : > "$DATA/baseline.txt"
    else
      lacks 'falta terminar la instalación'
    fi
    person "$CLONE/install/verify.zsh"
    exits 0
    lacks Mal:
  done
  person "$CLONE/install/uninstall.zsh" --remove-protections
  exits 0
  uninstall_root
  exits 0
  person "$CLONE/install/verify.zsh"
  exits 1
  same "$(snapshot "$CLONE")" "$before"
  same "$(repo "$CLONE" status --porcelain --ignored)" ''
}
