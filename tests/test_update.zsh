# La búsqueda de versiones: check-update.zsh con el git de verdad. Lo que guarda y anuncia está en test_updates.py.
#
# Un repositorio local hace de GitHub. Ninguna prueba usa la red ni el llavero: en su lugar hay un ssh simulado, que
# sin otra cosa falla. Los tiempos se cambian con `override`, así que nada espera de verdad.

source "$REPO/tests/build.zsh"

ID=dev.maccodeguard.update
WITH=()    # variables que alguien le deja a la búsqueda
BEFORE=()  # lo que la arranca

# entry VERSIÓN TEXTO: su parte de CHANGELOG.md.
entry() {
  print -rl -- "## $1 — 2026-12-30" '' '### Qué cambia para ti' '' "$2" '' '### Detalles técnicos' '' "Interno $1." ''
}

# publish VERSIÓN [CAMBIOS]: es lo que hay en main de GitHub, y la etiqueta vVERSIÓN si es una versión válida.
publish() {
  print -r -- "$1" > "$ORIGIN/VERSION"
  print -r -- "${2-$(entry $1 "Texto de $1.")}" > "$ORIGIN/CHANGELOG.md"
  repo "$ORIGIN" add -A
  repo "$ORIGIN" commit -q --allow-empty -m "$1"
  [[ $1 =~ '^[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}$' ]] || return 0
  repo "$ORIGIN" tag -f "v$1"
}

# publish_list NOMBRE LÍNEA: esa lista y su manifiesto cambian en main, sin una versión nueva.
publish_list() {
  print -r -- "$2" >> "$ORIGIN/src/repos/data/$1"
  "$PYTHON" -I -B "$REPO/tools/lists-manifest.py" --root "$ORIGIN" --today 2026-12-29
  repo "$ORIGIN" add -A
  repo "$ORIGIN" commit -q -m "lista $1"
}

use_clone() {
  "$PYTHON" -I -B -c 'import json, sys; print(json.dumps({"clone": sys.argv[1], "otra": "x"}))' "$1" \
    > "$DATA/config.json"
}

# prepare [NOMBRE]: mac-code-guard 1.0.0 instalado y al día, con su clon en ~/NOMBRE.
prepare() {
  make_home
  mkdir "$T/tmp" "$T/origin"
  ORIGIN=$T/origin CLONE="$T/home/${1:-clon}"
  ROOT_DIR="$T/root/Library/Application Support/MacCodeGuard"
  DATA="$T/home/Library/Application Support/MacCodeGuard"
  mkdir -p "$ROOT_DIR" "$DATA"
  cp -R "$REPO/src/" "$ROOT_DIR"
  print 1.0.0 > "$ROOT_DIR/VERSION"
  PROGRAM=$ROOT_DIR/check-update.zsh
  repo "$ORIGIN" init -q -b main
  mkdir -p "$ORIGIN/src/repos/data"
  cp "$REPO/src/repos/data/"{*.txt,lists.json} "$ORIGIN/src/repos/data/"
  publish 1.0.0
  repo "$T" clone -q "$ORIGIN" "$CLONE"
  use_clone "$CLONE"
  script ssh "echo x >> '$T/ssh'; echo 'ssh: Could not resolve hostname github.com' >&2; exit 255"
  override
}

# override CÓDIGO…: check-update.zsh lo carga antes de empezar, y solo si hay MACGUARD_TEST_ROOT.
override() { print -rl -- 'pause() { print $1 >> "$MACGUARD_TEST_ROOT/pauses"; }' "$@" > "$T/overrides.zsh"; }

become_search() {
  exec "${BEFORE[@]}" /usr/bin/env -i PATH=/usr/bin:/bin HOME="$T/home" TMPDIR="$T/tmp" MACGUARD_TEST_ROOT="$T" \
    PYTHON="$PYTHON" "${WITH[@]}" /bin/zsh -f "$PROGRAM" "$@"
}

# search [OPCIÓN…]: deja lo que imprime en OUT y su código en CODE. No puede quedar nada en la carpeta temporal.
search() {
  CODE=0
  OUT=$(become_search "$@" 2>&1) || CODE=$?
  no_leftovers
}
no_leftovers() {
  rm -f "$T/tmp/"xcrun_db*(N)  # es de Apple
  same "$(ls -A "$T/tmp")" ''
}

# fails MOTIVO [OPCIÓN…]: la búsqueda no se puede hacer por eso, y lo guarda.
fails() {
  search "${@[2,-1]}"
  exits 0
  same "$(known error)" "$1"
}

# known CAMPO: lo que dice update.json.
known() {
  "$PYTHON" -I -B -c '
import json, sys
with open(sys.argv[1]) as file: print(json.load(file)[sys.argv[2]])' "$DATA/update.json" $1
}

# Lo que dice de los cambios, sin la frase fija que va antes.
changes() { known summary | sed '1,/^$/d'; }

# lists_check CAMPO: lo que dice lists-check.json en ese campo, como JSON.
lists_check() {
  "$PYTHON" -I -B -c '
import json, sys
with open(sys.argv[1]) as file: print(json.dumps(json.load(file)[sys.argv[2]], ensure_ascii=False, sort_keys=True))' \
    "$DATA/lists-check.json" $1
}

# titles NIVEL: los títulos que hay en el registro, uno por línea.
titles() {
  [[ -e $DATA/events.jsonl ]] || return 0
  "$PYTHON" -I -B -c '
import json, sys
for line in open(sys.argv[1]):
    event = json.loads(line)
    if event["level"] == sys.argv[2]: print(event["title"])' "$DATA/events.jsonl" $1
}

# searched_ago HORAS: la última búsqueda buena fue hace ese tiempo.
searched_ago() {
  "$PYTHON" -I -B -c '
import json, sys
from datetime import datetime, timedelta
known = json.load(open(sys.argv[1]))
known["checked"] = (datetime.now().astimezone() - timedelta(hours=float(sys.argv[2]))).isoformat()
json.dump(known, open(sys.argv[1], "w"))' "$DATA/update.json" $1
}

# use_ssh CÓDIGO: el repositorio está en GitHub, y ssh hace eso.
use_ssh() {
  repo "$CLONE" remote set-url origin git@github.com:x/y.git
  script ssh "$1"
}
# connect [after]: el código de un ssh que sí se conecta, con el repositorio de la prueba. Con after, puede seguir.
connect() { print -r -- "${${1:-exec}#after} git-upload-pack '$ORIGIN'"; }

count() { [[ ! -e $1 ]] && print 0 || print $(( $(wc -l < "$1") )); }

# wait_for ORDEN…: hasta 15 s.
wait_for() {
  repeat 300; do "$@" && return; sleep 0.05; done
  print -r -- "No pasó a tiempo: $*"
  return 1
}

# --- Versiones ---

test_new_version_is_announced_once() {
  prepare
  publish 1.1.0
  search
  exits 0
  same "$OUT" ''  # nadie la está mirando
  same "$(known version) $(known error)" '1.1.0 None'
  same "$(changes)" '> Texto de 1.1.0.'
  searched_ago 21
  search
  search --force
  same "$(titles actualizacion)" 'Hay una versión nueva (1.1.0)'
  same "$(titles info)" ''
}

test_summary_joins_all_newer_versions() {
  prepare
  publish 1.2.0 "$(entry 1.2.0 'Texto nuevo.'; entry 1.1.0 'Texto de en medio.'; entry 1.0.0 'Texto viejo.')"
  search --force
  exits 0
  same "$(changes)" $'Versión 1.2.0\n> Texto nuevo.\n\nVersión 1.1.0\n> Texto de en medio.'
  [[ "$(known summary)" == 'Este aviso nunca te pide '* ]]
  same "$OUT" "Hay una versión nueva (1.2.0)

$(known summary)

Para instalarla, abre mac-code-guard y pulsa «Instalar»."
}

test_same_or_older_version_is_silent() {
  prepare
  search --force
  exits 0
  same "$OUT" 'No hay una versión nueva: tienes la 1.0.0.'
  print 1.10.0 > "$ROOT_DIR/VERSION"
  publish 1.9.0
  search --force
  same "$OUT" 'No hay una versión nueva: tienes la 1.10.0.'
  same "$(known version) $(known error)" '1.9.0 None'
  same "$(titles actualizacion)$(titles info)" ''
}

test_automatic_search_waits_20_hours() {
  prepare
  search
  publish 1.1.0
  search
  searched_ago 19
  search
  same "$(known version)" 1.0.0
  searched_ago 21
  search
  same "$(known version)" 1.1.0
  publish 1.2.0
  search --force  # alguien la pidió
  same "$(known version)" 1.2.0
}

# Lo que falló con --force no se queda 20 horas en el menú.
test_automatic_search_clears_the_error() {
  prepare
  search
  mv "$ORIGIN" "$T/lejos"
  search --force
  same "$(known error)" 'hubo un error inesperado'
  mv "$T/lejos" "$ORIGIN"
  publish 1.1.0
  search
  same "$(known version) $(known error)" '1.1.0 None'
  publish 1.2.0
  search
  same "$(known version)" 1.1.0  # otra vez cada 20 horas
}

test_without_a_published_version() {
  prepare
  repo "$ORIGIN" tag -d v1.0.0
  fails 'no hay una versión publicada' --force
  local tag
  for tag in v1.1.0-beta v1.1 v1.1.0.1 v12345.0.0 v1.1.0beta; do
    repo "$ORIGIN" tag "$tag"
    fails 'no hay una versión publicada' --force
  done
  same "$(known version)" None
}

test_tag_and_version_must_match() {
  prepare
  publish 1.1.0
  local bad
  for bad in "1.1.0 beta" "1.1.0${(l:100:)}" 1.2.0; do
    print -r -- "$bad" > "$ORIGIN/VERSION"
    repo "$ORIGIN" commit -qam "$bad"
    repo "$ORIGIN" tag -f v1.1.0
    fails 'la versión publicada está mal' --force
  done
  rm "$ORIGIN/VERSION"
  repo "$ORIGIN" commit -qam sin
  repo "$ORIGIN" tag -f v1.1.0
  fails 'la versión publicada está mal' --force
  mkdir "$ORIGIN/VERSION"
  print 1.1.0 > "$ORIGIN/VERSION/x"
  repo "$ORIGIN" add -A
  repo "$ORIGIN" commit -qm x
  repo "$ORIGIN" tag -f v1.1.0
  fails 'la versión publicada está mal' --force
  same "$(known version)" None
}

# Lo que cambia en main no se anuncia hasta que hay una etiqueta nueva.
test_main_changes_do_not_announce_until_tag() {
  prepare
  publish 1.1.0
  repo "$ORIGIN" tag -d v1.1.0
  search --force
  exits 0
  same "$OUT" 'No hay una versión nueva: tienes la 1.0.0.'
  publish 1.1.0
  search --force
  says 'Hay una versión nueva (1.1.0)'
}

test_changelog_that_cannot_be_used() {
  prepare
  publish 1.1.0 "$(entry 1.1.0 x)${(l:300000:: x:)}"
  search
  same "$(known version): $(changes)" '1.1.0: Esta versión no trae explicación.'
  repo "$ORIGIN" rm -qf CHANGELOG.md
  print 1.2.0 > "$ORIGIN/VERSION"
  repo "$ORIGIN" commit -qam x
  repo "$ORIGIN" tag -f v1.2.0
  search --force
  same "$(known version): $(changes)" '1.2.0: Esta versión no trae explicación.'
  publish 1.3.0 "$(entry 1.3.0 $'\e[2JHola\e]0;x\a')"
  search --force
  says 'Hola'
  [[ $OUT != *$'\e'* && $OUT != *$'\a'* && "$(cat "$DATA/"*)" != *(\\u001b|\\u0007)* ]]
}

# --- Listas ---

# Lo que dice lists-check.json de las listas nuevas: se guarda y no cambia nada instalado.
test_lists_without_changes_are_reported() {
  prepare
  search --force
  exits 0
  same "$OUT" 'No hay una versión nueva: tienes la 1.0.0.'
  same "$(lists_check available) $(lists_check error)" '{} null'
  [[ $(lists_check checked) != null ]]
  same "$(lists_check commit)" "\"$(repo "$ORIGIN" rev-parse main)\""
}

test_new_list_is_recorded_without_applying_it() {
  prepare
  search --force
  same "$(lists_check available)" '{}'
  publish_list known.txt 'nuevo.example'
  searched_ago 21
  search
  exits 0
  same "$OUT" ''
  "$PYTHON" -I -B - "$DATA/lists-check.json" "$ORIGIN/src/repos/data/lists.json" <<'END'
import json, sys
state = json.load(open(sys.argv[1]))
manifest = json.load(open(sys.argv[2]))
assert state["available"] == {"known.txt": manifest["lists"]["known.txt"]}, state["available"]
assert state["error"] is None and state["checked"], state
END
  same "$(lists_check error)" null
  diff -r "$REPO/src/repos/data" "$ROOT_DIR/repos/data"
  [[ ! -e $ROOT_DIR/etc/lists ]]
}

# Sin internet no se sabe nada nuevo, y lo que se sabía queda.
test_a_failed_search_does_not_touch_the_lists_state() {
  prepare
  search --force
  local before=$(<"$DATA/lists-check.json")
  mv "$ORIGIN" "$T/lejos"
  search --force
  same "$(known error)" 'hubo un error inesperado'
  same "$(<"$DATA/lists-check.json")" "$before"
  mv "$T/lejos" "$ORIGIN"
}

# Un manifiesto que no se entiende no borra lo que se sabía de las listas, ni estorba la búsqueda de versiones.
test_a_broken_lists_manifest_keeps_the_state_and_the_version() {
  prepare
  publish_list known.txt 'nuevo.example'
  search --force
  local available=$(lists_check available) checked=$(lists_check checked)
  print -r -- '{ esto no es json' > "$ORIGIN/src/repos/data/lists.json"
  repo "$ORIGIN" commit -qam manifiesto-roto
  publish 1.1.0
  search --force
  exits 0
  says 'Hay una versión nueva (1.1.0)'
  same "$(known version) $(known error)" '1.1.0 None'
  same "$(lists_check available) $(lists_check checked)" "$available $checked"
  [[ $(lists_check error) != null ]]
  diff -r "$REPO/src/repos/data" "$ROOT_DIR/repos/data"
  [[ ! -e $ROOT_DIR/etc/lists ]]
}

test_without_a_lists_manifest_in_main() {
  prepare
  search --force
  local before=$(lists_check checked)
  rm "$ORIGIN/src/repos/data/lists.json"
  repo "$ORIGIN" commit -qam sin-manifiesto
  publish 1.1.0
  search --force
  exits 0
  says 'Hay una versión nueva (1.1.0)'
  same "$(known version) $(known error)" '1.1.0 None'
  same "$(lists_check checked) $(lists_check available)" "$before {}"
  same "$(lists_check error)" '"No se pudo leer el manifiesto de listas del repositorio."'
}

# Lo que pasa de 64 KB no se lee: el límite es el del archivo que se guarda y lee la app.
test_a_lists_manifest_that_is_too_big_is_not_read() {
  prepare
  search --force
  local before=$(lists_check checked)
  "$PYTHON" -I -B -c 'import sys; open(sys.argv[1], "w").write(" " * (70 * 1024) + "{\"version\": 1}")' \
    "$ORIGIN/src/repos/data/lists.json"
  repo "$ORIGIN" add -A
  repo "$ORIGIN" commit -qm manifiesto-grande
  search --force
  exits 0
  same "$OUT" 'No hay una versión nueva: tienes la 1.0.0.'
  same "$(lists_check checked) $(lists_check available)" "$before {}"
  same "$(lists_check error)" '"No se pudo leer el manifiesto de listas del repositorio."'
}

# --- El clon ---

test_fetch_does_not_change_worktree() {
  umask 022
  prepare
  repo "$ORIGIN" tag etiqueta
  repo "$ORIGIN" branch otra
  publish 1.1.0
  print cambio >> "$CLONE/VERSION"
  print nuevo > "$CLONE/nuevo"
  print preparado > "$CLONE/preparado"
  repo "$CLONE" add preparado
  print 'algo de la persona' > "$CLONE/.git/FETCH_HEAD"
  state() {
    repo "$CLONE" status --porcelain
    repo "$CLONE" for-each-ref refs/heads refs/tags
    cat "$CLONE/.git/"{HEAD,FETCH_HEAD,config}
    (cd "$CLONE" && shasum .git/index $(ls))
  }
  local before=$(state)
  search
  same "$(known version)" 1.1.0
  same "$(state)" "$before"
  same "$(repo "$CLONE" for-each-ref --format='%(refname:lstrip=3)' refs/remotes/origin | sort)" $'HEAD\nmain'
  same "$(stat -f %Lp "$CLONE/.git/refs/remotes/origin/main")" 644
}

test_works_with_any_configuration_of_the_clone() {
  prepare
  local value
  for value in 'remote.origin.fetch +refs/heads/otra:refs/remotes/origin/otra' 'remote.origin.tagOpt --tags' \
    'fetch.prune true' 'fetch.recurseSubmodules true' 'submodule.recurse true' 'fetch.all true' 'color.ui always' \
    'core.pager false' 'log.showSignature true'; do
    repo "$CLONE" config ${=value}
  done
  repo "$CLONE" branch origin/main  # con el mismo nombre corto que la de GitHub
  repo "$CLONE" tag origin/main
  repo "$ORIGIN" tag etiqueta
  publish 1.1.0
  search
  same "$(known version) $(known error)" '1.1.0 None'
  same "$(repo "$CLONE" tag)" $'origin/main\nv1.0.0'
}

test_submodules_are_not_fetched() {
  prepare
  mkdir "$T/modulo"
  repo "$T/modulo" init -q -b main
  repo "$T/modulo" commit -q --allow-empty -m x
  repo "$ORIGIN" -c protocol.file.allow=always submodule --quiet add "$T/modulo" modulo
  publish 1.1.0
  repo "$T" -c protocol.file.allow=always clone -q --recurse-submodules "$ORIGIN" "$T/home/otro"
  repo "$T/home/otro" config fetch.recurseSubmodules true
  repo "$T/modulo" commit -q --allow-empty -m y
  repo "$ORIGIN/modulo" -c protocol.file.allow=always fetch -q
  repo "$ORIGIN/modulo" checkout -q origin/main
  publish 1.2.0
  use_clone "$T/home/otro"
  local before=$(repo "$T/home/otro/modulo" for-each-ref)
  search
  same "$(known version) $(known error)" '1.2.0 None'
  same "$(repo "$T/home/otro/modulo" for-each-ref)" "$before"
}

# git ordena el clon cada tanto en un proceso aparte, que seguiría corriendo después del límite.
test_search_does_not_start_maintenance() {
  prepare
  local name
  for name in 'fetch.unpackLimit 1' 'gc.autoPackLimit 1' 'gc.autoDetach false'; do repo "$CLONE" config ${=name}; done
  packs() { ls "$CLONE/.git/objects/pack/"*.pack | wc -l; }
  for name in 1.1.0 1.2.0 1.3.0; do
    publish $name
    search --force
  done
  (( $(packs) == 3 ))
  repo "$CLONE" -c maintenance.auto=true -c gc.auto=6700 fetch -q origin  # el de la persona sí los junta
  (( $(packs) < 3 ))
}

test_clone_with_any_name() {
  local name
  for name in $'Casa d\'Ñandú  "x" $(touch mal) [a]*' '-c' 'a:b' $'n\u0303'; do
    prepare "$name"
    publish 1.1.0
    search
    same "$name: $(known version)" "$name: 1.1.0"
  done
}

# Uno con poca historia, y otro que baja cada archivo cuando hace falta.
test_partial_clones() {
  prepare
  repo "$ORIGIN" config uploadpack.allowFilter true
  local option
  for option in --depth=1 --filter=blob:none; do
    publish 1.1.0
    repo "$T" clone -q $option "file://$ORIGIN" "$T/home/$option"
    use_clone "$T/home/$option"
    publish 1.2.0
    search --force
    same "$option: $(known version) $(changes)" "$option: 1.2.0 > Texto de 1.2.0."
  done
  # Si ese archivo no se puede bajar, es un fallo: no se anuncia una versión sin explicación.
  publish 1.3.0
  repo "$T/home/$option" fetch -q origin
  repo "$T/home/$option" cat-file -e origin/main:VERSION
  sed -i '' 's/^run() {/real_run() {/' "$ROOT_DIR/lib/git.zsh"
  override 'run() {
    [[ $* != *CHANGELOG* ]] && real_run "$@" && return
    print "Could not resolve host" > "$WORK/errors"
    return 1
  }'
  fails 'no hay conexión con GitHub' --force
  same "$(known version)" 1.2.0
}

test_missing_clone_reports_error() {
  prepare
  publish 1.1.0
  search
  rm -rf "$CLONE"
  fails 'no se encontró el clon' --force
  says 'No se pudieron buscar actualizaciones: no se encontró el clon.'
  same "$(known version) $(changes)" '1.1.0 > Texto de 1.1.0.'  # lo que ya se sabía
  print x > "$CLONE"
  fails 'no se encontró el clon' --force
  rm "$DATA/config.json"
  fails 'no se sabe dónde está el clon' --force
  use_clone home/clon
  fails 'no se sabe dónde está el clon' --force
}

test_clone_that_cannot_be_read() {
  prepare
  local folder
  for folder in "$CLONE" "$CLONE/.git"; do
    chmod 000 "$folder"
    search
    chmod 700 "$folder"
    exits 0
    same "${folder:t}: $(known error)" "${folder:t}: macOS no deja leer el clon"
  done
  print '[' >> "$CLONE/.git/config"
  fails 'hubo un error inesperado' --force
}

# La carpeta personal de alguien puede ser un repositorio, y git lo busca hacia arriba.
test_never_uses_the_repository_of_a_folder_above() {
  prepare
  publish 1.1.0
  repo "$T" clone -q "$ORIGIN" "$T/personal"
  mv "$T/personal/.git" "$T/home/.git"
  repo "$ORIGIN" commit -q --allow-empty -m x
  local before=$(repo "$T/home" for-each-ref)
  rm -rf "$CLONE/.git"
  fails 'no se encontró el clon' --force
  mkdir "$CLONE/.git"
  fails 'no se encontró el clon' --force
  same "$(repo "$T/home" for-each-ref)" "$before"
}

# --- Lo que recibe git ---

test_git_variables_from_outside_are_ignored() {
  prepare
  publish 1.1.0
  repo "$T" init -q -b main otro
  WITH=(GIT_DIR="$T/otro/.git" GIT_WORK_TREE="$T/otro" GIT_INDEX_FILE="$T/indice" GIT_OBJECT_DIRECTORY="$T/objetos"
    GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=remote.origin.url GIT_CONFIG_VALUE_0=/otro GIT_CEILING_DIRECTORIES="$T"
    GIT_EXEC_PATH=/no/existe GIT_TRACE="$T/traza" SECRETO=x LC_ALL=es_ES.UTF-8)
  search
  same "$(known version) $(known error)" '1.1.0 None'
  same "$(ls "$T")" $'bin\nhome\norigin\notro\noverrides.zsh\nroot\ntmp'
}

test_git_gets_only_what_it_needs() {
  prepare
  use_ssh '/usr/bin/env | sort > "'$T'/env"; exit 255'
  WITH=(USER=ana SSH_AUTH_SOCK=/agente SECRETO=x GIT_SSH_COMMAND=false GIT_SSH=false SSH_ASKPASS=/x DISPLAY=:0)
  search --force
  local name
  for name in USER=ana SSH_AUTH_SOCK=/agente "HOME=$T/home" "TMPDIR=$T/tmp" LC_ALL=C GIT_TERMINAL_PROMPT=0 \
    GIT_ASKPASS= SSH_ASKPASS_REQUIRE=never GCM_INTERACTIVE=never; do
    grep -qxF -- "$name" "$T/env"
  done
  not grep -qE '^(SECRETO|SSH_ASKPASS|DISPLAY|MACGUARD_TEST_ROOT|GIT_SSH)=' "$T/env"
  # Los programas del sistema van antes que los de Homebrew. git agrega su carpeta al comienzo.
  grep -qE "^PATH=(.*:)?$T/bin:/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin\$" "$T/env"
}

test_ssh_command_of_the_person_is_kept() {
  prepare
  use_ssh "printf '[%s]' \"\$@\" > '$T/args'; $(connect)"
  publish 1.1.0
  search
  same "$(known version) $(known error)" '1.1.0 None'
  [[ $(<"$T/args") == '[-o][BatchMode=yes][-o][ConnectTimeout=15]'*'[git@github.com]'* ]]
  print -rl -- '[includeIf "gitdir:~/"]' '  path = trabajo' > "$T/home/.gitconfig"
  print -rl -- '[core]' "  sshCommand = ssh -i '~/llave de Ana'" '  askPass = /usr/bin/false' > "$T/home/trabajo"
  search --force
  [[ $(<"$T/args") == '[-i][~/llave de Ana][-o][BatchMode=yes][-o][ConnectTimeout=15]'*'[git@github.com]'* ]]
}

# Con --force hay una Terminal, y ssh pregunta ahí aunque su entrada esté cerrada.
test_nothing_can_ask_in_the_terminal() {
  prepare
  use_ssh "(echo pregunta > /dev/tty) 2>/dev/null && touch '$T/asked'; touch '$T/ran'; exit 255"
  "$PYTHON" -I -B -c '
import os, pty, sys
child, terminal = pty.fork()
if not child: os.execv(sys.argv[1], sys.argv[1:])
try:
    while os.read(terminal, 1024): pass
except OSError: pass
os.waitpid(child, 0)' /usr/bin/env -i HOME="$T/home" TMPDIR="$T/tmp" MACGUARD_TEST_ROOT="$T" PYTHON="$PYTHON" \
    /bin/zsh -f "$PROGRAM" --force
  [[ -e $T/ran && ! -e $T/asked ]]
}

# --- Fallos ---

test_failure_logs_once_a_day() {
  prepare
  repo "$CLONE" remote set-url origin "$T/no-existe"
  search
  exits 0
  same "$OUT" ''
  search --force
  exits 0
  says 'No se pudieron buscar actualizaciones: hubo un error inesperado.'
  use_ssh 'echo "git@github.com: Permission denied (publickey)." >&2; exit 255'
  fails 'GitHub no te da acceso' --force
  same "$(titles info)" 'No se pudieron buscar actualizaciones: hubo un error inesperado'
  same "$(known version)" None
}

# Lo que dicen git, ssh y curl de verdad.
test_reasons() {
  prepare
  local curl="fatal: unable to access 'https://github.com/x/y.git/':"
  local end=$'\nfatal: Could not read from remote repository.\n\nPlease make sure you have the correct access rights'
  local lock="error: cannot lock ref 'refs/remotes/origin/main':"
  local running=$'\n\nAnother git process seems to be running in this repository, or the lock file may be stale'
  local -a cases=(
    offline "$curl Could not resolve host: github.com"
    offline "$curl Failed to connect to github.com port 443 after 75002 ms: Couldn't connect to server"
    offline "$curl Recv failure: Operation timed out"
    offline "$curl LibreSSL SSL_connect: SSL_ERROR_SYSCALL in connection to github.com:443"
    offline "$curl The requested URL returned error: 503"
    offline "ssh: Could not resolve hostname github.com: nodename nor servname provided, or not known$end"
    offline "ssh: connect to host github.com port 22: Operation not permitted$end"
    offline "kex_exchange_identification: Connection closed by remote host$end"
    offline "Read from remote host github.com: Network is unreachable$end"
    offline 'fatal: the remote end hung up unexpectedly'
    access "fatal: Authentication failed for 'https://github.com/x/y.git/'"
    access "fatal: could not read Username for 'https://github.com': terminal prompts disabled"
    access "fatal: repository 'https://github.com/x/y.git/' not found"
    access "$curl The requested URL returned error: 403"
    access "git@github.com: Permission denied (publickey).$end"
    access "ERROR: Repository not found.$end"
    access "ERROR: The 'x' organization has enabled or enforced SAML SSO.$end"
    forbidden 'fatal: Unable to read current working directory: Operation not permitted'
    forbidden "error: cannot open '.git/objects/x': Permission denied"
    version "fatal: couldn't find remote ref refs/heads/main"
    missing 'fatal: not a git repository (or any of the parent directories): .git'
    locked "$lock Unable to create '/x/.git/refs/remotes/origin/main.lock': File exists.$running"
    locked "$lock is at ${(l:40::a:)} but expected ${(l:40::b:)}"
    locked "$lock reference already exists"
    locked 'error: cannot lock references'
    forbidden "$lock Unable to create '/x/.git/refs/remotes/origin/main.lock': Permission denied"
    other "Host key verification failed.$end"
    other "$curl SSL certificate problem: self signed certificate"
    other ''
  )
  local reason text number=0 expected=''
  for reason text in "${cases[@]}"; do
    print -r -- "$text" > "$T/case$((++number))"
    expected+="$reason "
  done
  print -r -- "${(l:2000000::x:)} Could not resolve host" > "$T/case$((++number))"  # solo se mira el comienzo
  mkdir "$T/work"
  override "WORK='$T/work'" "for number in {1..$number}; do
    cp '$T/case'\$number '$T/work/errors'
    explain other
    print -n \"\$REASON \"
  done" exit
  search --force
  same "$OUT" "${expected}other "
}

test_address_with_a_token_is_never_shown() {
  prepare
  local token=ghp_''abcdefghijklmnopqrstuvwxyz0123456789  # inventado, y en partes, para quien busca credenciales
  repo "$CLONE" remote set-url origin "$T/$token/y.git"
  search --force
  repo "$CLONE" remote set-url origin "ssh://$token@github.com/x/y.git"
  script ssh 'echo "$@: Permission denied (publickey)." >&2; echo "$@"; exit 255'
  search --force
  says 'GitHub no te da acceso'
  not grep -rq ghp_ "$DATA" "$T/tmp"
  [[ $OUT != *ghp_* ]]
}

# git repite la ruta del clon en sus errores, y ls también.
test_name_of_the_clone_is_not_a_reason() {
  prepare
  local name
  for name in 'x timed out' 'x: Operation not permitted' "x': File exists"; do
    mv "$CLONE" "$T/home/$name"
    CLONE=$T/home/$name
    use_clone "$CLONE"
    chmod 000 "$CLONE"
    search
    chmod 700 "$CLONE"  # antes de comprobar: si falla, la carpeta se tiene que poder borrar
    same "$(known error)" 'macOS no deja leer el clon'
    mv "$CLONE/.git" "$T/git"
    fails 'no se encontró el clon'
    print -r -- "gitdir: $CLONE/nada" > "$CLONE/.git"
    fails 'no se encontró el clon'
    rm "$CLONE/.git"
    mv "$T/git" "$CLONE/.git"
  done
  [[ ! -e $T/pauses ]]
}

# Un disco de red, por ejemplo. Ahí el problema no es GitHub.
test_folder_that_does_not_answer() {
  prepare
  override 'functions -c run real_run' 'run() {
    [[ $1 == /bin/ls ]] || { real_run "$@"; return }
    print -r -- "ls: $CLONE/.git: Operation timed out" > "$WORK/errors"
    return 1
  }'
  fails 'no se encontró el clon' --force
  override LIMIT=1 'functions -c run real_run' 'run() {
    [[ $1 != /bin/ls ]] || set -- /bin/sleep 60
    real_run "$@"
  }'
  fails 'tardó demasiado' --force
}

# Dos búsquedas a la vez, o un «git pull» de la persona.
test_reference_in_use_is_tried_again() {
  prepare
  local lock=$CLONE/.git/refs/remotes/origin/main.lock
  publish 1.1.0
  touch "$lock"
  override "pause() { print \$1 >> '$T/pauses'; rm '$lock'; }"
  search --force
  same "$(known version) $(known error) $(<"$T/pauses")" '1.1.0 None 2'

  publish 1.2.0
  override
  # El otro git termina mientras el nuestro recibe lo mismo.
  use_ssh "$(connect after)
[ -e '$T/moved' ] || { touch '$T/moved'; git -C '$CLONE' fetch -q '$ORIGIN' +main:refs/remotes/origin/main; }"
  search --force
  same "$(known version) $(known error) $(count "$T/pauses")" '1.2.0 None 2'
  [[ -e $T/moved ]]
  same "$(titles info)" ''

  publish 1.3.0
  use_ssh "$(connect)"
  touch "$lock"
  fails 'otro programa usa el clon' --force
  same "$(count "$T/pauses")" 3
  fails 'otro programa usa el clon'
  same "$(count "$T/pauses")" 4  # sin otro intento un minuto después
  [[ -e $lock ]]  # no es nuestro
}

# Las demás pruebas cambian `pause` para no esperar.
test_pause_waits_what_it_is_told() {
  prepare
  real_pauses become_search --force
}

test_automatic_search_tries_twice() {
  prepare
  publish 1.1.0
  # Al despertar la Mac todavía no hay Wi-Fi.
  use_ssh "echo x >> '$T/ssh'; [ -e '$T/wifi' ] || { touch '$T/wifi'; echo 'Could not resolve hostname' >&2; exit 255; }
$(connect)"
  search
  same "$(known version) $(known error)" '1.1.0 None'
  same "$(titles info)" ''
  same "$(<"$T/pauses") $(count "$T/ssh")" '60 2'

  searched_ago 21
  use_ssh "echo x >> '$T/ssh'; echo 'Could not resolve hostname' >&2; exit 255"
  fails 'no hay conexión con GitHub'
  same "$(titles info)" 'No se pudieron buscar actualizaciones: no hay conexión con GitHub'
  same "$(count "$T/pauses") $(count "$T/ssh")" '2 4'

  fails 'no hay conexión con GitHub' --force  # alguien la está mirando
  same "$(count "$T/pauses") $(count "$T/ssh")" '2 5'

  use_ssh "echo x >> '$T/ssh'; echo 'Permission denied (publickey)' >&2; exit 255"
  fails 'GitHub no te da acceso'
  same "$(count "$T/pauses") $(count "$T/ssh")" '2 6'
}

# --- Límites ---

# hang CÓDIGO: un ssh que no termina, con un ayudante que tampoco. Deja sus números en $T/pids.
hang() {
  use_ssh "$1
/bin/sleep 60 &
echo \$\$ \$! > '$T/pids.new'
mv '$T/pids.new' '$T/pids'
while :; do /bin/sleep 1; done"
}

nothing_left() {
  local pid
  for pid in $(<"$T/pids"); do not kill -0 $pid 2>/dev/null; done
}

test_hanging_program_ends_with_everything_it_started() {
  prepare
  override LIMIT=3
  hang "trap 'echo termina >> \"$T/ended\"; exit' TERM"
  fails 'tardó demasiado' --force
  nothing_left
  same "$(<"$T/ended")" termina  # git y ssh pudieron ordenar lo suyo
  hang "trap '' TERM; echo x >> '$T/tries'"
  fails 'tardó demasiado'
  nothing_left
  same "$(<"$T/pauses") $(count "$T/tries")" '60 2'  # la automática lo intentó otra vez, con todo su tiempo
}

# launchd la corre en segundo plano, y ahí macOS alarga varias veces las esperas cortas.
test_limits_are_real_time_in_the_background() {
  prepare
  BEFORE=(/usr/sbin/taskpolicy -b)
  # El tiempo se mide desde adentro, y los 5 s empiezan cuando el ssh simulado ya corre: con la Mac ocupada, zsh, git y
  # Python tardan segundos en arrancar en segundo plano.
  override LIMIT=300 'zselect() {
    builtin zselect "$@"
    (( ! start )) && [[ -e $MACGUARD_TEST_ROOT/pids ]] || return 0
    start=$EPOCHREALTIME DEADLINE=$(( EPOCHREALTIME + 5 ))
  }' 'functions -c search real_search' 'search() {
    local -F start=0
    local result=0
    real_search || result=$?
    print $(( EPOCHREALTIME - start )) > "$MACGUARD_TEST_ROOT/lasted"
    return result
  }' 'functions -c stop real_stop' 'stop() {
    local -F start=$EPOCHREALTIME
    (( RUNNING )) && real_stop && print $(( EPOCHREALTIME - start )) > "$MACGUARD_TEST_ROOT/ending"
  }'
  hang "trap '' TERM"
  fails 'tardó demasiado' --force
  local -F 1 lasted=$(<"$T/lasted") ending=$(<"$T/ending")
  nothing_left
  print "Duró $lasted s, y $ending s en terminarlo"
  (( 7 <= lasted && lasted < 15 ))  # 5 del límite y 2 entre TERM y KILL. Contando esperas eran más de 20
  (( 2 <= ending && ending < 5 ))
}

test_ended_search_leaves_nothing_running() {
  prepare
  hang ''
  become_search > "$T/out" 2>&1 &
  local search=$! code=0
  wait_for test -e "$T/pids"
  kill $search
  wait $search || code=$?
  same "$code $(<"$T/out")" '143 '
  nothing_left
  no_leftovers
  [[ ! -e $DATA/update.json ]]
}

# La carpeta que se borra al final es siempre la propia, aunque la Terminal tenga una variable con ese nombre.
test_only_its_own_folder_is_deleted() {
  prepare
  mkdir "$T/valioso"
  WITH=(WORK="$T/valioso")
  script mktemp 'kill -TERM $PPID; exit 1'
  search --force
  [[ -d $T/valioso ]]
}

test_real_times() {
  prepare
  WITH=(EPOCHREALTIME=5)  # con una variable así, zsh no pone su reloj
  override 'print "$LIMIT $RETRY_AFTER $LOCK_WAIT"' '(( EPOCHREALTIME > 5 ))' exit
  search
  exits 0
  same "$OUT" '120 60 2'
}

# --- El programa ---

test_exit_codes() {
  prepare
  local option
  for option in --version x ''; do
    search "$option"
    exits 2
    says 'Uso: check-update.zsh [--force]'
  done
  search --force --force
  exits 2
  [[ ! -e $DATA/update.json ]]
  mkdir "$DATA/update.json"
  search
  exits 1
  search --force
  exits 1
  says 'no se pudo guardar'
  rm "$ROOT_DIR/lib/git.zsh"
  search
  exits 1
  one_line
  rm "$ROOT_DIR/lib/common.zsh"
  search
  exits 1
  one_line
}

test_works_from_the_repository() {
  prepare
  mkdir "$T/repo"
  mv "$ROOT_DIR" "$T/repo/src"
  mv "$T/repo/src/VERSION" "$T/repo"
  PROGRAM=$T/repo/src/check-update.zsh
  publish 1.1.0
  search --force
  says 'Hay una versión nueva (1.1.0)'
}

# git corre lo que diga la configuración de la persona: nunca con Acceso total al disco.
test_launcher_never_searches() {
  not grep -rlE 'check-update|updates\.py|git\.zsh' "$REPO/app/launcher" "$REPO/src/mac-code-guard.zsh" "$REPO/src/lib/"*.zsh
}

test_plist() {
  plutil -lint -s "$REPO/launchd/update.plist"
  plist_is "$REPO/launchd/update.plist" '{"Label": "'$ID'", "RunAtLoad": true, "StartInterval": 21600,
    "ProcessType": "Background", "LimitLoadToSessionType": "Aqua",
    "ProgramArguments": ["/bin/zsh", "-f", "/Library/Application Support/MacCodeGuard/check-update.zsh"]}'
}

# Lo que lee la persona cuando sale una versión: la de VERSION tiene su texto, corto.
test_changelog_explains_this_version() {
  "$PYTHON" -I -B - "$REPO" <<'END'
import re, sys
sys.path.insert(0, sys.argv[1] + "/src/lib")
import updates
version = open(sys.argv[1] + "/VERSION").read().strip()
changelog = open(sys.argv[1] + "/CHANGELOG.md").read()
versions = re.findall(r"^## (\S+) — \d{4}-\d\d-\d\d$", changelog, re.M)
assert versions[0] == version and len(versions) == len(re.findall("^## ", changelog, re.M)), versions
changes = updates.read_changes(changelog)
for name in versions:
    lines = changes[updates.numbers(name)].splitlines()
    assert 1 <= len(lines) <= 6, (name, lines)
assert changelog.count("### Detalles técnicos") == len(versions)
END
}
