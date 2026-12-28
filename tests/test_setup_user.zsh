# Pruebas de install/setup-user.zsh: las protecciones de la persona, con un HOME falso y programas simulados.

# setup_user [VARIABLE=VALOR…] -- [OPCIÓN…]: lo corre como desde la Terminal de la persona, con los días de espera de la
# Mac simulada. Deja lo que imprime en OUT y su código en CODE.
setup_user() {
  local -a vars
  while (( $# )) && [[ $1 != -- ]]; do vars+=("$1"); shift; done
  shift
  CODE=0
  OUT=$(cd "$T" && env -i HOME="$T/home" PATH="$T/bin:/usr/bin:/bin" SHELL=/bin/zsh MACGUARD_TEST_ROOT="$T" "${vars[@]}" \
    /bin/zsh "${SCRIPT:-$REPO/install/setup-user.zsh}" "$@" 2>&1) || CODE=$?
}
# clone: una copia del repositorio en $CLONE, o lo que se mira de ella
clone() {
  CLONE=$T/copia
  mkdir -p "$CLONE/.git"
  touch "$CLONE/.git/HEAD"
}
lacks() {
  local text
  for text in "$@"; do
    [[ $OUT != *"$text"* ]] || { print -r -- "Sobra «$text» en: $OUT"; return 1; }
  done
}
untouched() {
  local -a files=("$T/home/"*(DN) "$T/home/Library/Application Support/"*(DN))
  [[ "$files" == "$T/home/Library" ]] || { print -r -- "Se escribió: $files"; return 1; }
}
# programs NPM PNPM BUN: con esas versiones
programs() {
  stub npm "$1"
  stub pnpm "$2"
  stub bun "$3"
}
config() { print -r -- "$(<"$T/home/Library/Application Support/MacCodeGuard/config.json")"; }

test_everything_is_applied_and_the_guard_agrees() {
  setup  # con las secciones de la vigilancia
  clone
  rm ~/.npmrc ~/.zshrc ~/.bunfig.toml
  rm -r ~/Library/Preferences/pnpm
  print -rl -- 'npmAuthToken: secreto' 'enableScripts: true' 'npmPreapprovedPackages:' "- '@company/*'" > ~/.yarnrc.yml
  touch "$T/root/usr/local/bin/yarn"
  print -rl -- '//registry.npmjs.org/:_authToken=secreto' 'min-release-age=2' 'ignore-scripts=true' > ~/.npmrc
  print -rl -- '[ install ]' 'exact = true' '[install.scopes]' 'a = "b"' > ~/.bunfig.toml
  print -rn -- 'export A=1' > ~/.zshrc
  programs 11.19.0 11.0.0 1.3.0
  setup_user -- --clone "$CLONE"
  exits 0
  says '~/.npmrc: se agregaron' '  npm: listo.' '  pnpm: listo.' '  bun: listo.' '  yarn: listo' '  Terminal: listo.' \
    'Terminal nueva'
  lacks secreto
  check_supply_chain
  nothing
  [[ $(config) == '{"clone": "'$CLONE'"}' ]]
  local before=$(find "$T/home" -type f -exec shasum {} + | sort)
  setup_user -- --clone "$CLONE"
  exits 0
  [[ $before == "$(find "$T/home" -type f -exec shasum {} + | sort)" ]]
}

test_nothing_is_installed() {
  make_home
  setup_user --
  exits 0
  says '  npm: listo para cuando lo instales.' '  pnpm: listo para cuando lo instales.' '  bun: listo para cuando lo instales.'
  grep -q '^min-release-age=7$' "$T/home/.npmrc"
  grep -q '^minimumReleaseAge: 10080$' "$T/home/Library/Preferences/pnpm/config.yaml"
  grep -q '^minimumReleaseAge = 604800$' "$T/home/.bunfig.toml"
  [[ $(<"$T/home/.yarnrc.yml") == $'npmMinimalAgeGate: 10080\nenableScripts: false' ]]
  grep -q 'MacCodeGuard/shell.zsh' "$T/home/.zshrc"
}

# chosen TEXTO: eso dice el archivo con los días de espera.
chosen() {
  local folder="$T/root/Library/Application Support/MacCodeGuard/etc"
  mkdir -p "$folder"
  print -r -- "$1" > "$folder/wait-days"
}

test_the_chosen_wait_is_applied() {
  local days minutes seconds
  for days minutes seconds in 1 1440 86400 30 43200 2592000; do
    setup  # con las secciones de la vigilancia
    chosen $days
    rm ~/.npmrc ~/.bunfig.toml ~/.yarnrc.yml ~/Library/Preferences/pnpm/config.yaml
    touch "$T/root/usr/local/bin/yarn"
    setup_user --
    exits 0
    grep -qx "min-release-age=$days" ~/.npmrc
    grep -qx "minimumReleaseAge: $minutes" ~/Library/Preferences/pnpm/config.yaml
    grep -qx "minimumReleaseAge = $seconds" ~/.bunfig.toml
    grep -qx "npmMinimalAgeGate: $minutes" ~/.yarnrc.yml
    check_supply_chain
    nothing
    print x > ~/.zshrc
    print -r -- '{a: 1}' > ~/Library/Preferences/pnpm/config.yaml
    setup_user --
    exits 1
    says "    minimumReleaseAge: $minutes"
  done
}

test_a_damaged_wait_is_said_and_counts_as_seven() {
  make_home
  chosen 0
  setup_user --
  exits 0
  says 'No se pudieron leer los días de espera que elegiste: «' 'no tiene uno de estos números: 1, 3, 7, 14 o 30' \
    'Se usan 7. Elígelos otra vez en «Ajustes».' '  npm: listo'
  grep -qx 'min-release-age=7' "$T/home/.npmrc"
}

test_one_failure_does_not_stop_the_others() {
  make_home
  print -r -- '{a: 1}' > "$T/home/f"
  print -rl -- 'npmAuthToken: secreto' 'npmMinimalAgeGate: 7d' > "$T/home/.yarnrc.yml"
  mkdir -p "$T/home/Library/Preferences/pnpm"
  mv "$T/home/f" "$T/home/Library/Preferences/pnpm/config.yaml"
  mkdir "$T/home/.npmrc"
  setup_user --
  exits 1
  says '  npm: falta algo' '  pnpm: falta algo' '  bun: listo' '  Terminal: listo' 'min-release-age=7' \
    'minimumReleaseAge: 10080' '  yarn: falta algo. Arriba dice qué hacer con ~/.yarnrc.yml.' \
    $'    npmMinimalAgeGate: 10080\n    enableScripts: false'
  lacks secreto
  [[ $(<"$T/home/.yarnrc.yml") == $'npmAuthToken: secreto\nnpmMinimalAgeGate: 7d' ]]
  grep -q 604800 "$T/home/.bunfig.toml"
  grep -q shell.zsh "$T/home/.zshrc"
}

test_data_folder_that_cannot_be_written() {
  make_home
  print x=y > "$T/home/.npmrc"
  ln -s /nada "$T/home/Library/Application Support/MacCodeGuard"
  clone
  setup_user -- --clone "$CLONE"
  exits 1
  says 'No se pudo guardar la configuración' '  npm: falta algo' '  Terminal: falta algo'
  [[ $(<"$T/home/.npmrc") == x=y ]]
}

test_config_that_cannot_be_written() {
  make_home
  mkdir -p "$T/home/Library/Application Support/MacCodeGuard/config.json"
  clone
  setup_user -- --clone "$CLONE"
  exits 1
  says 'No se pudo guardar la configuración' '  npm: listo' '  Terminal: listo'
}

# --- config.json ---

test_config_keeps_what_it_has() {
  make_home
  clone
  setup_user --
  [[ ! -e "$T/home/Library/Application Support/MacCodeGuard/config.json" ]]
  setup_user -- --clone "$CLONE"
  [[ $(config) == '{"clone": "'$CLONE'"}' ]]
  setup_user --
  [[ $(config) == '{"clone": "'$CLONE'"}' ]]
}

test_wrong_options_change_nothing() {
  make_home
  clone
  mkdir "$T/vacía"
  local line
  for line in '--clone' '--clone copia' "--clone $T/no-existe" "--clone $T/vacía" '--contact Ana' '--otra' 'x' "--clone $CLONE x"; do
    setup_user -- ${=line}
    exits 2
    untouched
  done
  setup_user HOME= --
  exits 2
}

test_clone_may_be_a_worktree() {
  make_home
  mkdir "$T/otra"
  print 'gitdir: /x' > "$T/otra/.git"
  setup_user -- --clone "$T/otra"
  exits 0
  [[ $(config) == '{"clone": "'$T/otra'"}' ]]
}

test_root_is_refused() {
  make_home
  mkdir -p "$T/repo/install"
  cp -R "$REPO/src" "$T/repo"
  cp "$REPO/install/"*.py "$T/repo/install"
  sed 's/EUID/((0))/' "$REPO/install/setup-user.zsh" > "$T/repo/install/setup-user.zsh"
  SCRIPT=$T/repo/install/setup-user.zsh setup_user --
  exits 1
  says 'sin sudo'
  untouched
}

# --- Versiones ---

test_old_versions_say_how_to_update() {
  make_home
  programs 11.18.0 10.33.0 1.2.99
  setup_user --
  exits 0  # todo se aplicó, y sirve en cuanto actualice
  says 'npm: puesto, pero todavía no protege. npm 11.18.0 ' 'npm install -g npm@11' 'pnpm 10.33.0 ' 'pnpm self-update' \
    'bun 1.2.99 ' 'bun upgrade'
  lacks 'npm: listo' 'bun: listo'
  programs 12.0.0 12.30.1 2.0.0
  setup_user --
  says '  npm: listo.' '  pnpm: listo.' '  bun: listo.'
}

test_npm_12_keeps_its_stricter_values() {
  make_home
  programs 12.1.0 11.0.0 1.3.0
  setup_user --
  not grep -qE 'allow-(git|remote)' "$T/home/.npmrc"
  grep -q strict-allow-scripts=true "$T/home/.npmrc"
}

test_version_that_cannot_be_seen() {
  make_home
  # Una no termina y deja un hijo con la salida abierta, otra imprime sin parar, y otra dice algo raro
  script npm 'perl -e "use POSIX; setsid(); sleep 30" & echo $! > "'"$T"'/child"; sleep 30'
  script pnpm 'yes hola'
  script bun 'printf "1.3.0\\033[2J\\n"; exit 1'
  float SECONDS=0
  setup_user --
  kill "$(<"$T/child")" 2>/dev/null || true
  (( SECONDS < 25 )) || { print -r -- "Tardó $SECONDS s"; return 1; }
  not pgrep -f "$T/bin/npm"
  exits 0
  says 'npm: puesto. No se pudo ver la versión' 'pnpm: puesto. No se pudo ver la versión' 'bun: puesto. No se pudo ver la versión'
  lacks $'\e'
}

test_version_is_asked_away_from_any_project() {
  make_home
  # En la carpeta de un proyecto, npm lee su .npmrc, y corepack descarga la versión de pnpm que pida
  script pnpm 'echo "$PWD|$COREPACK_ENABLE_NETWORK|$*|$(cat)" >> "'"$T"'/asked"; echo 11.0.0'
  setup_user -- <<< entrada
  [[ $(<"$T/asked") == '/|0|--version|' ]]
}

test_npm_that_nvm_loads_later() {
  make_home
  mkdir -p "$T/home/.nvm/versions/node/v24.0.0/bin"
  touch "$T/home/.nvm/versions/node/v24.0.0/bin/npm"
  setup_user --
  exits 0
  says 'npm: puesto. No se pudo ver la versión'
}

# Con cualquier orden, yarn corre código del proyecto de la carpeta, y corepack puede descargar otro.
test_yarn_is_never_run() {
  make_home
  local program
  for program in yarn yarnpkg corepack; do script $program "echo $program >> '$T/ran'; echo 4.10.0"; done
  setup_user --
  exits 0
  local yarn='yarn: listo para la 4.10 o una más nueva, y para yarn 1 desde una Terminal con npm-guard. Las demás no esperan.'
  says $'para cuando lo instales.\n  '$yarn$'\n  Terminal: '
  [[ ! -e $T/ran ]]
}

# --- Otras carpetas, otra Terminal ---

test_other_configuration_folders_are_reported() {
  make_home
  programs 11.19.0 11.0.0 1.3.0
  mkdir "$T/otra"
  local variable
  for variable in NPM_CONFIG_USERCONFIG npm_config_userconfig; do
    setup_user $variable="$T/otra/npmrc" --
    exits 1
    says "npm: puesto, pero no protege: $variable" 'Si ya está ahí, sigue.'
    says '  pnpm: listo.' '  bun: listo.' '  Terminal: listo.'
  done
  setup_user XDG_CONFIG_HOME="$T/otra" --
  exits 1
  says 'pnpm: puesto, pero no protege: XDG_CONFIG_HOME' 'bun: puesto, pero no protege: XDG_CONFIG_HOME' '  npm: listo.'
  setup_user PNPM_CONFIG_HOME="$T/otra" --
  exits 1
  says 'pnpm: puesto, pero no protege: PNPM_CONFIG_HOME' '  bun: listo.'
  setup_user ZDOTDIR="$T/otra" --
  exits 1
  says 'Terminal: puesto, pero no protege: ZDOTDIR' '  npm: listo.'
  [[ -z $(ls -A "$T/otra") ]]  # ahí no se escribe
  # Esta cambia el nombre del archivo, y no la carpeta
  for variable in YARN_RC_FILENAME yarn_rc_filename; do
    setup_user $variable=.otro.yml --
    exits 1
    says "  yarn: puesto, pero no protege: $variable hace que yarn lea otro archivo. Copia ahí lo que tiene ~/.yarnrc.yml de" \
      '  npm: listo.' '  bun: listo.'
    setup_user $variable=.yarnrc.yml --
    exits 0
    says '  yarn: listo'
  done

  setup_user ZDOTDIR="$T/home/" NPM_CONFIG_USERCONFIG="$T/home/.npmrc" PNPM_CONFIG_HOME="$T/home/Library/Preferences/pnpm" --
  exits 0
  lacks 'no protege'
  # Un enlace al mismo archivo también sirve
  mkdir "$T/otra/pnpm"
  ln -s "$T/home/Library/Preferences/pnpm/config.yaml" "$T/otra/pnpm/config.yaml"
  ln -s "$T/home/.bunfig.toml" "$T/otra/.bunfig.toml"
  setup_user XDG_CONFIG_HOME="$T/otra" --
  exits 0
}

test_another_shell_is_reported() {
  make_home
  setup_user SHELL=/opt/homebrew/bin/fish --
  exits 0
  says 'Terminal: puesto, pero tu Terminal usa fish' 'solo cargan en zsh' \
    'Las protecciones de npm, pnpm, bun y yarn 4.10 o más nuevo sí funcionan.'
  setup_user SHELL=$'/bin/\e[2Jx' --
  lacks $'\e'
}

test_variables_of_the_terminal_do_not_matter() {
  make_home
  mkdir "$T/modules"
  print 'raise SystemExit(9)' > "$T/modules/json.py"
  setup_user PYTHONPATH="$T/modules" PYTHON=/usr/bin/false EUID=0 --
  exits 0
}
