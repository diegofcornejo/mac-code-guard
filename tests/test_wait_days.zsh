# Los días de espera: el programa de administrador, y el comando que después cambia los archivos de la persona.
# Cómo se lee y se escribe el número está en test_wait_days.py.

# --- El programa de root ---

# protected: una copia de lo que corre como administrador, en $COPY. Su Python es $T/bin/python, simulado.
protected() {
  make_home
  COPY="${T:A}/l'été dev"  # usa su ruta sin enlaces, y /var, donde está $TMPDIR, es uno
  mkdir -p "$COPY/"{lib,etc} "$T/evil"
  cp "$REPO/src/wait-days.zsh" "$COPY"
  cp "$REPO/src/lib/"{own_list,wait_days}.py "$COPY/lib"
  print -r -- "$T/bin/python" > "$COPY/etc/python"
}

# run_protected ARGUMENTO…: con un entorno que elige cualquiera. Así tampoco sale el de quien corre la prueba.
run_protected() {
  print 'echo evil' | tee "$T/evil/.zshenv" "$T/evil/.zshrc" > "$T/evil/print"
  CODE=0
  OUT=$(env -i HOME="$T/evil" ZDOTDIR="$T/evil" FPATH="$T/evil" MODULE_PATH="$T/evil" PATH="$T/evil:$T/bin" IFS=/a \
    MACGUARD_TEST_ROOT="$T" WAIT_DAYS="$T/evil/wait-days" ROOT_DIR="$T/evil" HERE="$T/evil" PYTHON="$T/evil/python" \
    PYTHONPATH="$T/evil" DYLD_INSERT_LIBRARIES="$T/evil/x" CODE=0 /bin/zsh -f "$COPY/wait-days.zsh" "$@" 2>&1) || CODE=$?
}

test_root_program_ignores_environment() {
  protected
  script python 'for word; do printf "[%s]" "$word"; done; echo; env; exit ${CODE:-1}'
  run_protected "a b'\$(id)"
  exits 1  # el del Python simulado: CODE no le llegó
  [[ ${OUT%%$'\n'*} == "[-I][-B][$COPY/lib/wait_days.py][$COPY/etc/wait-days][set][a b'\$(id)]" ]]
  [[ $OUT != *(evil|MACGUARD|HOME=)* ]]

  local content
  for content in '' "$T/bin/no-existe" "$T/evil"; do
    print -r -- "$content" > "$COPY/etc/python"
    run_protected 3
    exits 3
    one_line
    says 'No se cambió nada' 'Vuelve a instalarlo'
  done
  rm "$COPY/etc/python"
  run_protected 3
  exits 3
  one_line
}

test_root_program_changes_only_its_file() {
  protected
  print -r -- "$PYTHON" > "$COPY/etc/python"
  run_protected 30
  exits 0
  [[ -z $OUT && $(<"$COPY/etc/wait-days") == 30 ]]
  local text
  for text in 0 2 7d -1 '' show set ${(l:400::9:)}; do
    run_protected "$text"
    exits 1
    one_line
    says 'Puedes elegir 1, 3, 7, 14 o 30 días.'
  done
  run_protected
  exits 2
  run_protected 3 7
  exits 2
  [[ $(<"$COPY/etc/wait-days") == 30 ]]
  [[ $(cd "$T/evil" && print -r -- *(DN)) == '.zshenv .zshrc print' ]]
}

# --- mac-code-guard --update-wait ---

# waits NPM PNPM BUN YARN: lo que esperan los archivos, en la unidad de cada uno.
waits() {
  local got=$(sed -n 's/^min-release-age=//p' ~/.npmrc)
  got+=" $(sed -n 's/^minimumReleaseAge: //p' ~/Library/Preferences/pnpm/config.yaml)"
  got+=" $(sed -n 's/^minimumReleaseAge = //p' ~/.bunfig.toml)"
  got+=" $(sed -n 's/^npmMinimalAgeGate: //p' ~/.yarnrc.yml)"
  [[ $got == "$*" ]] || { print -r -- "Esperan: $got"; return 1; }
}
# logged: el nivel, el título y el detalle de cada cosa del registro.
logged() {
  "$PYTHON" -I -B -c 'import json, sys
for line in open(sys.argv[1]):
    event = json.loads(line)
    print(event["level"], event["title"], event["detail"], event["action"], sep=" | ")' "$DATA/events.jsonl"
}

test_update_wait_changes_the_files() {
  setup
  wait_of 3
  guard --update-wait 7
  exits 0
  [[ $OUT == '~/.npmrc: npm ahora espera 3 días.
~/Library/Preferences/pnpm/config.yaml: pnpm ahora espera 3 días.
~/.bunfig.toml: bun ahora espera 3 días.
~/.yarnrc.yml: yarn ahora espera 3 días.' ]]
  waits 3 4320 259200 4320
  grep -qx 'enableScripts: false' ~/.yarnrc.yml
  [[ $(logged) == "info | La espera pasó de 7 a 3 días | $OUT | " ]]
  [[ -f $DATA/request-check ]]
}

test_update_wait_says_one_day_and_thirty() {
  setup
  wait_of 1
  print -rl -- min-release-age=30 strict-allow-scripts=true > ~/.npmrc
  guard --update-wait 30
  exits 0
  [[ $OUT == '~/.npmrc: npm ahora espera 1 día.' ]]
  [[ $(logged) == 'info | La espera pasó de 30 a 1 día | '* ]]
  waits 1 10080 604800 10080  # los otros no eran los 30 de antes, y son más que 1
}

test_update_wait_with_a_longer_one_of_the_person() {
  setup
  wait_of 3
  print -rl -- min-release-age=30 strict-allow-scripts=true > ~/.npmrc
  print -r -- 'minimumReleaseAge: 43200' > ~/Library/Preferences/pnpm/config.yaml
  print -rl -- '[install]' 'minimumReleaseAge = 2592000' > ~/.bunfig.toml
  print -r -- 'npmMinimalAgeGate: 43200' > ~/.yarnrc.yml
  guard --update-wait 7
  exits 0
  one_line
  says 'No hubo que cambiar los archivos de npm, pnpm, bun y yarn: ya esperaban 3 días o más.'
  waits 30 43200 2592000 43200
  [[ $(logged) == 'info | La espera pasó de 7 a 3 días | No hubo que cambiar'* ]]
}

test_update_wait_says_what_the_person_has_to_do() {
  setup
  wait_of 30
  local broken='{minimumReleaseAge: 10080}'
  print -r -- $broken > ~/Library/Preferences/pnpm/config.yaml
  guard --update-wait 7
  exits 1
  says '~/.npmrc: npm ahora espera 30 días.' '~/.bunfig.toml: bun ahora espera 30 días.' \
    '~/Library/Preferences/pnpm/config.yaml: no se entiende' 'Ponle a mano «minimumReleaseAge: 43200»; si tienes uno mayor'
  [[ $(<~/Library/Preferences/pnpm/config.yaml) == $broken ]]
  [[ $(logged) == 'info | La espera pasó de 7 a 30 días | '*'Ponle a mano «minimumReleaseAge: 43200»; si'* ]]
  [[ -f $DATA/request-check ]]
}

# La ventana muestra las primeras. Con todo mal son ocho: dos de npm, de pnpm y de yarn, una de bun y la del registro.
test_everything_that_update_wait_says_fits_in_the_window() {
  setup
  wait_of 3
  print -rl -- min-release-age=x before=1 > ~/.npmrc
  print -rl -- 'minimumReleaseAge: x' 'minimumReleaseAgeStrict: false' > ~/Library/Preferences/pnpm/config.yaml
  print -rl -- '[install]' 'minimumReleaseAge = x' > ~/.bunfig.toml
  print -rl -- 'npmMinimalAgeGate: x' "npmPreapprovedPackages: ['*']" > ~/.yarnrc.yml
  mkdir -p "$DATA/events.jsonl"
  guard --update-wait 7
  exits 1
  local -a said=("${(@f)OUT}")
  local limit=$(sed -n 's/.*\.prefix(\([0-9]*\))$/\1/p' "$REPO/app/bar/Commands.swift")
  print -r -- "Dice $#said líneas y caben $limit: $OUT"
  (( $#said == 8 && limit == 8 ))
  [[ $said[8] == 'El cambio no quedó en el registro'* ]]
}

test_update_wait_with_a_damaged_number() {
  setup
  local text
  for text in '' 0 2 7d $'3\n7'; do
    wait_of "$text"
    guard --update-wait 7
    exits 1
    one_line
    says 'No se pudieron leer los días de espera que elegiste' 'no tiene uno de estos números' 'Elígelos otra vez en «Ajustes».'
  done
  rm "$ROOT_DIR/etc/wait-days"
  ln -s "$T/otro" "$ROOT_DIR/etc/wait-days"
  guard --update-wait 7
  exits 1
  says 'es un enlace'
  waits 7 10080 604800 10080
  [[ ! -e $DATA ]]
}

# Sin número elegido, son 7: así está quien actualizó desde la 1.1.0.
test_update_wait_without_a_number() {
  setup
  guard --update-wait 7
  exits 0
  [[ ! -e $DATA/events.jsonl ]]  # no pasó de 7 a 7
  waits 7 10080 604800 10080
  print -rl -- strict-allow-scripts=true > ~/.npmrc
  guard --update-wait 7
  exits 0
  says 'npm ahora espera 7 días.'
  [[ ! -e $DATA/events.jsonl ]]
}

test_update_wait_that_cannot_be_saved() {
  setup
  wait_of 3
  print x > "$DATA"
  guard --update-wait 7
  exits 1
  says 'no se cambió, porque antes no se pudo guardar un respaldo' 'no quedó en el registro'
  waits 7 10080 604800 10080
}

test_update_wait_wrong_usage() {
  setup
  wait_of 3
  local args
  for args in --update-wait '--update-wait 7 3' '--update-wait 0' '--update-wait 7d' '--update-wait -1' '--update-wait 2'; do
    guard ${=args}
    exits 2
    says --help
  done
  waits 7 10080 604800 10080
  [[ ! -e $DATA ]]
  guard --help
  says --update-wait
}
