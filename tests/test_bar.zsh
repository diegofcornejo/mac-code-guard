# La app del ícono: lo que decide sin pantalla (tests/bar/main.swift), su ventana (tests/bar/window.swift) y cómo se
# compila.
#
# Se compila de verdad una sola vez para todo el archivo, en una carpeta de caché de la prueba, o en la que tests/all.zsh da
# en MACGUARD_BUILT a las partes en que lo reparte. Por eso ninguna prueba cambia lo que hay ahí. La app no se abre nunca:
# saldría un ícono en la barra de menú de quien corre las pruebas. Lo que se ve se comprueba a mano.

source "$REPO/tests/build.zsh"

BUILT=${MACGUARD_BUILT:-$TMPDIR}/bar
CLONE=$BUILT/clone
HOUSE="$BUILT/Casa d'Ñandú"
STAGE=$HOUSE/Library/Caches/mac-code-guard-build/stage
APP=$STAGE/MacCodeGuardBar.app
PROGRAM=$BUILT/bar-tests
RUNS=  # lo que corre in_swift en lugar de PROGRAM; vacío, para que no venga de quien corre las pruebas
WINDOW=$BUILT/window-tests

ID=dev.maccodeguard.bar
INSTALLED='/Library/Application Support/MacCodeGuard'
PURE=("$REPO/app/bar/"{Model,LogRows,Overview,Sections,Recommendations,Browsers,Notices,Commands,WatchList,Monitor,Repositories}.swift)

compile_for_real() {
  mkdir -p "$HOUSE" &&
    clone "$CLONE" &&
    only_app "$CLONE" bar "$BUILT/modules" &&
    HOME="$HOUSE" zsh "$CLONE/install/build.zsh" &&
    swift_program "$PROGRAM" $PURE "$REPO/"{app/bar/Icon,tests/bar/main}.swift &&
    window_code "$BUILT/window" &&
    swift_program "$WINDOW" "$BUILT/window/"*.swift
}

swift_program() {
  /usr/bin/env -i PATH=/usr/bin:/bin HOME="$HOUSE" DEVELOPER_DIR=${APPLE_TOOLS%/usr/bin} "$APPLE_TOOLS/swiftc" \
    -sdk "${APPLE_TOOLS%/usr/bin}/SDKs/MacOSX.sdk" -target $(uname -m)-apple-macos14.0 \
    -module-cache-path "$BUILT/modules" -o "$1" "${@:2}"
}

# window_code CARPETA: la app con las pruebas de la ventana en lugar de su main.swift. Es una app de prueba, que no pide
# permiso para las notificaciones.
window_code() {
  mkdir "$1" &&
    cp "$REPO/app/bar/"*.swift "$1" &&
    cp "$REPO/tests/bar/window.swift" "$1/main.swift" &&
    sed -i '' 's|^let testRoot = ""|let testRoot = "/prueba"|' "$1/Commands.swift"
}

# compile_once: la parte que llega primero compila. Las demás esperan su turno y ya lo encuentran, también si falló.
compile_once() {
  [[ ! -e $BUILT ]] || return 0
  compile_for_real > "$BUILT.log" 2>&1 && : > "$BUILT/ready"
}

# compiled: las pruebas y la app ya existen.
compiled() {
  [[ -e $BUILT/ready ]] || (alone compile_once) || true
  if [[ ! -x $PROGRAM || ! -x $WINDOW || ! -x $APP/Contents/MacOS/MacCodeGuardBar ]]; then
    cat "$BUILT.log"
    return 1
  fi
}

# in_swift GRUPO…: corre a la vez esos grupos de tests/bar/main.swift, cada uno con su propia Mac simulada.
in_swift() {
  compiled
  make_home
  local group root failed=0
  local -a running
  for group in "$@"; do
    root=$T/$group/root$INSTALLED
    mkdir -p "$T/$group/"{bin,root/etc} "$T/$group/home/Library/Application Support" "$root/etc"
    cp -R "$REPO/"{src/*,VERSION} "$root"
    mkdir "$root/install"
    cp "$REPO/install/user_config.py" "$root/install"
    print -rl -- 'domain sitio-raro.com' 'file .config/alias.zsh' > "$root/etc/own-list"
    # Con env -i, si una falla no imprime las variables de quien corre las pruebas.
    /usr/bin/env -i PATH=/usr/bin:/bin HOME="$T/$group" "${RUNS:-$PROGRAM}" $group "$T/$group" > "$T/$group.out" 2>&1 &
    running+=($!)
  done
  for group in "$@"; do
    wait $running[1] || { failed=1; print -r -- "--- $group"; grep -v '^$' "$T/$group.out" | head -20 }
    shift running
  done
  return $failed
}

# Lo mismo, con los grupos de tests/bar/window.swift. PROGRAM no cambia: es donde `compiled` deja y busca el otro programa.
in_window() { RUNS=$WINDOW in_swift "$@"; }

# La primera prueba que corre compila los dos programas, y en una parte de tests/all.zsh puede ser una de la ventana.
test_a_window_test_compiles_both() {
  make_home
  compile_for_real() { print -r -- "$PROGRAM $WINDOW" > "$T/compiles"; }
  in_swift() { MACGUARD_COMPILE_TURN= TMPDIR=$T BUILT=$T/nothing compiled > /dev/null || true; }
  in_window
  same "$(<$T/compiles)" "$BUILT/bar-tests $BUILT/window-tests"
}

# tests/all.zsh reparte este archivo. Compilar en cada parte tardaba más que las pruebas, y con la Mac ocupada pasaba del límite.
test_the_parts_share_what_is_compiled() {
  make_home
  export MACGUARD_COMPILE_TURN=$T/turn MACGUARD_BUILT
  : > "$T/turn"
  # part NOMBRE CÓDIGO: una parte, con su propia carpeta temporal, que compila con CÓDIGO.
  part() {
    local compiler=$2
    mkdir -p "$T/$1"
    TMPDIR=$T/$1
    source "$REPO/tests/test_bar.zsh"
    compile_for_real() {
      print compila >> "$MACGUARD_BUILT/times"
      mkdir -p "$APP/Contents/MacOS"
      sleep 0.5
      eval "$compiler"
    }
    compiled
  }
  # parts CÓDIGO: dos a la vez. Deja en CODES cómo salió cada una.
  parts() {
    MACGUARD_BUILT=$(mktemp -d "$T/built.XXXXXX")
    local name
    local -a running
    CODES=()
    for name in a b; do (part $name "$1") > "$T/$name.out" 2>&1 & running+=($!); done
    for name in $running; do wait $name && CODES+=(0) || CODES+=($?); done
    same "$(<"$MACGUARD_BUILT/times")" compila
  }
  parts 'for file in "$PROGRAM" "$WINDOW" "$APP/Contents/MacOS/MacCodeGuardBar"; do cp /usr/bin/true "$file"; done'
  same "$CODES" '0 0'
  # Si no compila, las dos dicen por qué.
  parts 'print "error: no compila"; return 1'
  same "$CODES" '1 1'
  same "$(grep -hx 'error: no compila' "$T/"{a,b}.out)" $'error: no compila\nerror: no compila'
}

test_log() { in_swift log hostile filters search cleared reading; }
test_log_rows() { in_swift rows rowsapart cutlog roworder manyrows lengths secondline story; }
test_what_a_row_says() { in_swift wholestory waitingrows visiblerows; }
test_state() { in_swift icon hiddenicon open summary check checkagain ended unchecked; }
test_overview() { in_swift protections protectiontexts unseennames combinations codes overview; }
test_window() { in_swift dates times advice choice tablenote clicks protectionnames areas settings statewords; }
test_notices_and_menu() { in_swift notify announcer blocked hiddenalert version menu; }
test_recommendations() { in_swift texts firewall slowfirewall reminder afterfirewall wrongdates; }
test_browsers() { in_swift browserstates browserthings browsersdiffer browserdoubts browsersfile browsernotes marks pending; }
test_browsers_and_what_is_open() { in_swift browserowners sharednames lyingbrowsers browsersreadlate; }
test_browser_watch() { in_swift browserwatch; }
test_npm_guard_switch() { in_window npmswitch; }
test_uninstall_button() { in_window uninstall; }
test_update_button() { in_window update; }
test_finish_button() { in_window finish; }
test_reading_never_stops() { in_swift monitor; }
test_what_others_ask_for() { in_swift requests; }
test_what_it_runs() { in_swift place environment run problems script watchlist projectrows build repositories updateinstall; }
test_wait() { in_swift wait waitchange seenwait; }
test_icon() { in_swift drawings; }
test_with_the_real_programs() { in_swift orders listorders projects report unseenparts realstories reallist realbrowsers; }
test_lists() { in_swift listscheck listsinfo listsdates listsrow listsorders listsreal listsmonitor listsview listsflow; }

test_log_gets_to_the_event() { in_window few some many person; }
test_window_follows_the_watch() { in_window reads whole stops scroll; }
test_log_rows_say_all() { in_window drawn years ended behind; }
test_what_to_do_is_always_in_view() { in_window tight; }
test_recommendations_are_seen() { in_window recommend; }
test_browsers_are_seen() { in_window browsers; }
test_browser_watch_is_in_the_card() { in_window watchcard watchrow; }
test_wait_is_chosen_in_settings() { in_window choose nochange; }
test_trusted_projects_are_shown() { in_window projects; }
test_lists_warning_is_seen_in_the_window() { in_window listswarning; }

# all_are_run FUNCIÓN PROGRAMA: cada grupo del programa está en una línea «test_… { FUNCIÓN … }».
all_are_run() {
  local code=0 all
  all=$("$2") || code=$?
  (( code == 2 ))
  same "$(sed -nE "s/^test_.*\{ $1 (.*); \}\$/\1/p" "$REPO/tests/test_bar.zsh" | tr ' ' '\n' | sort)" "$all"
}

test_every_group_is_run() {
  compiled
  all_are_run in_swift "$PROGRAM"
  all_are_run in_window "$WINDOW"
}

# Lo que decide se prueba sin pantalla, así que esos archivos no pueden usarla.
test_model_does_not_use_the_screen() {
  same "$(cat $PURE | grep '^import' | sort -u)" $'import Combine\nimport Foundation'
}

test_address_of_the_project_is_written_once() {
  same "$(grep -hoE 'github\.com/diegofcornejo/mac-code-guard' "$REPO"/app/*/*.swift | wc -l | tr -d ' ')" 1
}

# openers CARPETA: cada línea que puede abrir una dirección, por cualquier camino: macOS, un enlace de SwiftUI, un texto con
# Markdown, otro programa o una página dentro de la app.
openers() {
  local ways='NSWorkspace|openURL|Link\(|\.link *[:=]|LSOpen|/usr/bin/open|"open"|open location|markdown|LocalizedStringKey'
  ways+='|\]\([a-z]|WK[A-Z]|WebView|SFSafari|URLSession|URLRequest|contentsOf: *URL'
  (cd "$1" && grep -rIE "$ways" . || true)
}

# addresses CARPETA: las que están escritas en el código, enteras o el comienzo de una.
addresses() {
  grep -rhoE --include='*.swift' '[a-z][a-z0-9+.-]*://[^" ]*|"[a-z][a-z0-9+.-]*:[^" ]+' "$1" | tr -d '"' | LC_ALL=C sort
}

# Una dirección que saliera de un archivo la podría elegir otro programa. Las que arma el código las comprueban los grupos
# settings y build.
test_app_opens_only_known_addresses() {
  make_home
  local way
  local -a ways=(
    'NSWorkspace.shared.open(url)' 'let mac = NSWorkspace.shared' '@Environment(\.openURL) var go' 'LSOpenCFURLRef(url, nil)'
    'Link("Ver", destination: url)' 'text.link = url' '[.link: url]' 'spawn(["/usr/bin/open", path])' 'run("open", path)'
    'script("open location \(path)")' 'AttributedString(markdown: text)' 'Text(LocalizedStringKey(text))'
    'Text("Mira [esto](https://ejemplo.com)")' 'WKWebView()' 'URLSession.shared' 'String(contentsOf: URL(string: path)!)'
  )
  mkdir "$T/app"
  for way in $ways; do
    print -r -- "$way" > "$T/app/a.swift"
    same "$(openers "$T/app")" "./a.swift:$way"
  done
  print -rl -- 'let a = "https://ejemplo.com/x"' 'Text("Mira https://ejemplo.com")' 'let b = "mailto:a@ejemplo.com"' \
    > "$T/app/a.swift"
  same "$(addresses "$T/app")" $'https://ejemplo.com\nhttps://ejemplo.com/x\nmailto:a@ejemplo.com'

  same "$(openers "$REPO/app" | LC_ALL=C sort)" './bar/RepositoriesView.swift:              Link("Ver el reporte en OSV", destination: url)
./bar/SettingsView.swift:func show(_ url: URL) { NSWorkspace.shared.open(url) }
./bar/Uninstall.swift:  NSWorkspace.shared.open([file], withApplicationAt: terminal, configuration: .init()) { _, error in'
  # Con la Terminal, solo el desinstalador y el actualizador, que están en la carpeta de root.
  same "$(grep -hoE 'let terminal = URL\([^)]*\)' "$REPO"/app/bar/*.swift)" \
    'let terminal = URL(fileURLWithPath: "/System/Applications/Utilities/Terminal.app")'
  same "$(grep -hE 'openInTerminal' "$REPO"/app/*/*.swift | grep -v '///' | sed 's/^ *//' | LC_ALL=C sort)" \
    'func openInTerminal(_ path: String, then: @escaping (Bool) -> Void) {
open: @escaping (String, @escaping (Bool) -> Void) -> Void = openInTerminal,
open: @escaping (String, @escaping (Bool) -> Void) -> Void = openInTerminal, ask: @escaping WaitActions.Ask'
  same "$(grep -oE '[^.[:alnum:]_]open\([^)]*\)' "$REPO/app/bar/Uninstall.swift")" ' open(monitor.place.uninstaller)'
  same "$(grep -oE '[^.[:alnum:]_]open\(monitor[^)]*\)' "$REPO/app/bar/"*.swift | sed 's/.*://' | LC_ALL=C sort)" \
    $' open(monitor.place.uninstaller)\n open(monitor.place.updater)'
  same "$(grep -hE 'var updater' "$REPO"/app/bar/*.swift)" '  var updater: String { code + "/install/update.command" }'
  same "$(grep -hE 'var uninstaller' "$REPO"/app/bar/*.swift)" '  var uninstaller: String { code + "/install/uninstall.command" }'
  same "$(grep -oE '[^.[:alnum:]]show\([^)]*\)' "$REPO/app/bar/SettingsView.swift" | LC_ALL=C sort)" \
    $' show(Page.changelog.url)\n show(_ url: URL)\n show(link)\n show(page.url)'
  # Las de las extensiones de cada navegador solo se copian.
  same "$(addresses "$REPO/app")" "arc://extensions
brave://extensions
chrome://extensions
chrome://extensions
chrome://extensions
chrome://extensions
chrome://extensions
edge://extensions
https://
https://bun.sh
https://git-scm.com
https://github.com/abiosoft/colima
https://github.com/apple/container
https://github.com/diegofcornejo/mac-code-guard
https://github.com/google/osv-scanner
https://github.com/hagezi/dns-blocklists
https://nodejs.org
https://objective-see.org/products/lulu.html
https://osv.dev
https://osv.dev/vulnerability/
https://pnpm.io
https://www.debian.org
https://www.npmjs.com
https://www.python.org
https://www.swift.org
https://www.urlvoid.com/scan/
https://yarnpkg.com
opera://extensions
vivaldi://extensions
x-apple.systempreferences:com.apple.Notifications-Settings.extension
x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles"
}

# Un cuadro modal detiene la app hasta que la persona responda, y una alerta que llegue mientras tanto no se avisaría.
test_app_has_no_modal_boxes() {
  same "$(grep -nE 'runModal\(|beginModalSession' "$REPO"/app/bar/*.swift || true)" ''
}

# Dos compiladores a la vez usarían 3 GB.
test_compilers_take_turns() {
  make_home
  export MACGUARD_COMPILE_TURN=$T/turn
  : > "$T/turn"
  compiler() { print empieza >> "$T/log"; sleep 0.2; print termina >> "$T/log"; }
  (alone compiler) &
  (alone compiler) &
  wait
  same "$(<"$T/log")" $'empieza\ntermina\nempieza\ntermina'
}

# --- La app ---

test_app_is_signed_and_hardened() {
  compiled
  has_the_icon "$APP"
  codesign --verify --strict "$APP"
  local signature=$(codesign -dv "$APP" 2>&1)
  [[ $signature == *'flags=0x10002(adhoc,runtime)'* && $signature == *"Identifier=$ID"$'\n'* ]]
  same "$(codesign -d --entitlements - "$APP" 2>/dev/null)" ''
  same "$(lipo -archs "$APP/Contents/MacOS/MacCodeGuardBar")" $(uname -m)
  same "$(minimum "$APP/Contents/MacOS/MacCodeGuardBar")" 14.0
  same "$(plutil -extract LSMinimumSystemVersion raw "$APP/Contents/Info.plist")" 14.0
}

# También que compile sin advertencias.
test_build_says_what_it_does() {
  compiled
  same "$(<"$BUILT.log")" $'Compilando MacCodeGuardBar.app…\nListo: el resultado está en '"$STAGE"
}

test_plists() {
  local agent=$REPO/launchd/bar.plist info=$REPO/app/bar/Info.plist
  plutil -lint -s "$agent" "$info"
  plist_is "$agent" '{"Label": "'$ID'", "RunAtLoad": true, "KeepAlive": true, "LimitLoadToSessionType": "Aqua",
    "ProgramArguments": ["'$INSTALLED'/MacCodeGuardBar.app/Contents/MacOS/MacCodeGuardBar"]}'
  plist_is "$info" '{"CFBundleIdentifier": "'$ID'", "CFBundleName": "mac-code-guard",
    "CFBundleDisplayName": "mac-code-guard", "CFBundleExecutable": "MacCodeGuardBar",
    "CFBundlePackageType": "APPL", "CFBundleInfoDictionaryVersion": "6.0", "CFBundleDevelopmentRegion": "es",
    "CFBundleIconFile": "AppIcon", "LSUIElement": true}'
}

# Cualquier programa puede abrir la app con las variables y los argumentos que quiera.
test_app_takes_no_paths_from_who_opens_it() {
  same "$(grep -hE 'testRoot =' "$REPO"/app/bar/*.swift)" 'let testRoot = ""'
  # Solo para quedarse con las variables que macOS les pone a sus servicios.
  same "$(grep -hE 'getenv|CommandLine\.|processInfo\.(environment|arguments)' "$REPO"/app/bar/*.swift)" \
    '  let system = ProcessInfo.processInfo.environment.filter { $0.key.hasPrefix("XPC_") || $0.key.hasPrefix("__CF") }'
}

test_test_app_cannot_pass_for_the_real_one() {
  make_home
  fast_clone "$T/repo"
  build "$T/repo" --test-root "$T/una Mac"
  built_with "$T/repo" 0
  local app=$(built "$T/repo")/test
  same "$(ls -A "$app")" MacCodeGuardBar.app  # ni .srchash, ni código, ni la lanzadora
  same "$(ls -A "${app:h}")" test
  same "$(plutil -extract CFBundleIdentifier raw "$app/MacCodeGuardBar.app/Contents/Info.plist")" $ID.test
  [[ $(codesign -dv "$app/MacCodeGuardBar.app" 2>&1) == *"Identifier=$ID.test"$'\n'* ]]
  same "$(grep 'testRoot =' "$T/repo.tools/usr/bin/swiftc.source")" "let testRoot = \"$T/una Mac\""
}

# Si el cambio no se hiciera, la app de prueba usaría los datos de verdad.
test_test_app_needs_the_known_line() {
  make_home
  fast_clone "$T/repo"
  sed -i '' 's/^let testRoot = ""/let testRoot: String = ""/' "$T/repo/app/bar/Commands.swift"
  build "$T/repo" --test-root /una-mac
  built_with "$T/repo" 1
  same "$(ls -A "$(built "$T/repo")")" ''
}
