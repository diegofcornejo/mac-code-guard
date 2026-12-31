# La pregunta antes de git clone en zsh: sin Terminal se detiene, los dueños de confianza y las copias locales pasan,
# y al analizar se clona el commit revisado con git simulado.

fake_git() {
  mkdir -p "$T/bin"
  cat > "$T/bin/git" <<'PY'
#!/usr/bin/python3
import json, os, sys
args = sys.argv[1:]
cwd = os.getcwd()
index = 0
while index < len(args):
    if args[index] == "-c":
        index += 2
    elif args[index] == "-C":
        cwd = args[index + 1]
        index += 2
    else:
        break
rest = args[index:]
if rest and rest[0] == "clone":
    target = rest[-1]
    os.makedirs(target, exist_ok=True)
    sys.exit(0)
if rest and rest[0] == "checkout":
    open(os.path.join(cwd, ".head"), "w").write(rest[-1])
    sys.exit(0)
if rest and rest[0] == "rev-parse":
    if rest[1] == "HEAD":
        print(open(os.path.join(cwd, ".head")).read())
    else:
        print(open(os.path.join(cwd, ".head")).read())
    sys.exit(0)
sys.exit(0)
PY
  chmod +x "$T/bin/git"
}

data_and_reports() {
  mkdir -p "$T/home/Library/Application Support/MacCodeGuard"
  print 'on' > "$T/home/Library/Application Support/MacCodeGuard/git-clone-prompt"
  print -r -- '{"v":1,"reports":[{"v":1,"id":"r1","checked":"2026-12-28T10:00:00-03:00","address":"https://github.com/a/b.git","branch":"main","commit":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","conclusion":"review","findings":[],"phases":{},"missing":[],"unchecked":[],"installed":false,"coverage":[0,0],"candidates":[],"text":""}]}' > "$T/home/Library/Application Support/MacCodeGuard/repositories.json"
}

test_shell_loads_clone_guard_with_csh_quotes() {
  make_home
  HOME="$T/home" /bin/zsh -fc '
    setopt csh_junkie_quotes
    source "$1" && (( ${+functions[mac-code-guard]} && ${+functions[_clone_guard_run]} )) &&
      [[ ${functions[git]} == *_clone_guard_run* && -o csh_junkie_quotes ]]' _ "$REPO/src/shell.zsh"
}

test_clone_guard_off_and_pass() {
  make_home
  mkdir -p "$T/home/Library/Application Support/MacCodeGuard" "$T/bin"
  print '#!/bin/sh\necho "GIT:$*"' > "$T/bin/git"
  chmod +x "$T/bin/git"
  local out
  out=$(HOME="$T/home" PATH="$T/bin:/usr/bin:/bin:/usr/sbin:/sbin" /bin/zsh -fc \
    'source "$1"; git clone https://github.com/alguien/prueba x' _ "$REPO/src/clone-guard.zsh" </dev/null 2>&1)
  [[ $out == "GIT:clone https://github.com/alguien/prueba x" ]] || { print -r -- "apagada: $out"; return 1; }
  data_and_reports
  out=$(HOME="$T/home" PATH="$T/bin:/usr/bin:/bin:/usr/sbin:/sbin" /bin/zsh -fc \
    'source "$1"; git clone ./local x' _ "$REPO/src/clone-guard.zsh" </dev/null 2>&1)
  [[ $out == "GIT:clone ./local x" ]] || { print -r -- "local: $out"; return 1; }
  out=$(HOME="$T/home" PATH="$T/bin:/usr/bin:/bin:/usr/sbin:/sbin" /bin/zsh -fc \
    'source "$1"; git clone https://github.com/alguien/prueba x' _ "$REPO/src/clone-guard.zsh" </dev/null 2>&1) && {
      print -r -- "sin Terminal no se detuvo: $out"; return 1; }
  [[ $out == *"mac-code-guard --analyze-repo"* && $out == *"MAC_CODE_GUARD_CLONE=once git clone"* ]] || {
    print -r -- "sin Terminal no dijo las órdenes: $out"; return 1; }
  out=$(HOME="$T/home" PATH="$T/bin:/usr/bin:/bin:/usr/sbin:/sbin" /bin/zsh -fc \
    'source "$1"; MAC_CODE_GUARD_CLONE=once git clone https://github.com/alguien/prueba x' _ "$REPO/src/clone-guard.zsh" </dev/null 2>&1)
  [[ $out == "GIT:clone https://github.com/alguien/prueba x" ]] || { print -r -- "una vez: $out"; return 1; }
}

test_clone_guard_command_enable_disable_and_status() {
  make_home
  guard clone-guard status
  exits 0
  says 'La pregunta antes de clonar está apagada.'
  guard clone-guard enable
  exits 0
  says 'La pregunta antes de clonar quedó encendida.'
  guard clone-guard status
  exits 0
  says 'La pregunta antes de clonar está encendida.'
  guard clone-guard disable
  exits 0
  says 'La pregunta antes de clonar quedó apagada.'
  guard clone-guard status
  exits 0
  says 'La pregunta antes de clonar está apagada.'
  guard clone-guard
  exits 2
  guard clone-guard siempre
  exits 2
}

test_clone_guard_trusted_passes() {
  make_home
  data_and_reports
  mkdir -p "$T/bin"
  print '#!/bin/sh\necho "GIT:$*"' > "$T/bin/git"
  chmod +x "$T/bin/git"
  HOME="$T/home" /usr/bin/python3 -I -B "$REPO/src/repos/clone_guard.py" trust github.com alguien
  local out
  out=$(HOME="$T/home" PATH="$T/bin:/usr/bin:/bin:/usr/sbin:/sbin" /bin/zsh -fc \
    'source "$1"; git clone https://github.com/alguien/prueba x' _ "$REPO/src/clone-guard.zsh" </dev/null 2>&1)
  [[ $out == "GIT:clone https://github.com/alguien/prueba x" ]] || { print -r -- "confiado: $out"; return 1; }
}

test_clone_guard_analyzes_and_clones_commit() {
  make_home
  data_and_reports
  fake_git
  mkdir -p "$T/clones"
  local out
  out=$(cd "$T/clones" && HOME="$T/home" PATH="$T/bin:/usr/bin:/bin:/usr/sbin:/sbin" /bin/zsh -fc \
    'source "$1"
     function mac-code-guard { print -r -- "ANALIZADO:$*"; return 1; }
     _clone_guard_analyze "https://github.com/a/b" ""' _ "$REPO/src/clone-guard.zsh" <<< $'n\n\ns\n' 2>&1) || {
      print -r -- "falló el análisis: $out"; return 1; }
  [[ $out == *"ANALIZADO:--analyze-repo https://github.com/a/b"* ]] || { print -r -- "no analizó: $out"; return 1; }
  [[ $out != *"--install"* ]] || { print -r -- "instaló sin pedirlo: $out"; return 1; }
  [[ $out != *"--review-package-code"* ]] || { print -r -- "revisó el código sin pedirlo: $out"; return 1; }
  [[ $(<"$T/clones/b/.head") == aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa ]] || { print -r -- "no quedó el commit"; return 1; }
}

test_clone_guard_notice_only_once() {
  make_home
  data_and_reports
  mkdir -p "$T/cli/repos"
  print -r -- 'print("Motor de prueba")' > "$T/cli/repos/sandbox_info.py"
  cp "$REPO/src/shell.zsh" "$T/cli/"
  cat > "$T/cli/mac-code-guard.zsh" <<'ZSH'
[[ ${MACGUARD_QUIET_INSTALL_NOTICE-} == 1 ]] || print 'Los servidores externos pueden ver tu IP.'
print -r -- "color:${NO_COLOR-unset} motor:${MACGUARD_QUIET_ENGINE-unset} args:$*"
ZSH
  HOME="$T/home" NO_COLOR=privado /bin/zsh -fc '
    source "$1"
    source "$2"
    _clone_guard_folder=${1:h}
    _clone_guard_analyze https://github.com/a/b ""' _ "$T/cli/shell.zsh" "$REPO/src/clone-guard.zsh" \
    <<< $'s\n\n\n' > "$T/output" 2>&1 && return 1
  [[ $(grep -c 'pueden ver tu IP' "$T/output") == 1 ]] || return 1
  [[ $(<"$T/output") == *"color:1 motor:1 args:--analyze-repo https://github.com/a/b --install"* ]] || return 1
  [[ $(<"$T/output") == *"¿Clonar el repositorio? [s/N]"*"no se clonó nada"* ]] || return 1
  HOME="$T/home" MACGUARD_QUIET_INSTALL_NOTICE=1 /bin/zsh -fc '
    unset NO_COLOR
    source "$1"
    mac-code-guard --analyze-repo https://github.com/a/b --install' _ "$T/cli/shell.zsh" > "$T/output"
  [[ $(grep -c 'pueden ver tu IP' "$T/output") == 1 ]] || return 1
  [[ $(<"$T/output") == *"color:unset motor:unset"* ]]
}

test_clone_guard_requires_explicit_word() {
  make_home
  data_and_reports
  fake_git
  mkdir -p "$T/clones"
  sed -i '' 's/"conclusion":"review"/"conclusion":"no"/' "$T/home/Library/Application Support/MacCodeGuard/repositories.json"
  (cd "$T/clones" && HOME="$T/home" PATH="$T/bin:/usr/bin:/bin" /bin/zsh -fc '
    source "$1"
    function mac-code-guard { return 1; }
    _clone_guard_analyze https://github.com/a/b "" && exit 1
    [[ ! -d b ]] || exit 1
    _clone_guard_analyze https://github.com/a/b ""' _ "$REPO/src/clone-guard.zsh" \
    <<< $'n\nn\ns\nn\nn\nclonar' > "$T/output" 2>&1) || return 1
  [[ -f "$T/clones/b/.head" && $(<"$T/output") == *"escribe «clonar»"* ]]
}

test_clone_guard_asks_package_code() {
  make_home
  data_and_reports
  fake_git
  mkdir -p "$T/clones"
  local out
  out=$(cd "$T/clones" && HOME="$T/home" PATH="$T/bin:/usr/bin:/bin:/usr/sbin:/sbin" /bin/zsh -fc \
    'source "$1"
     function mac-code-guard { print -r -- "ANALIZADO:$*"; return 1; }
     _clone_guard_analyze "https://github.com/a/b" ""' _ "$REPO/src/clone-guard.zsh" <<< $'n\ns\ns\n' 2>&1) || {
      print -r -- "falló el análisis: $out"; return 1; }
  [[ $out == *"¿Buscar dominios en el código de los paquetes? [s/N]"* ]] || { print -r -- "no preguntó: $out"; return 1; }
  [[ $out == *"Los servidores externos pueden ver tu IP."$'\n'*"Las consultas a OSV incluyen nombres y versiones de paquetes."$'\n'* ]] || {
    print -r -- "el aviso no va una nota por línea: $out"; return 1; }
  [[ $out == *"Tarda varios minutos más y no ejecuta nada."$'\n'*"OSV y las fechas de publicación se consultan siempre."* ]] || {
    print -r -- "el aviso del código no va una nota por línea: $out"; return 1; }
  [[ $out == *"ANALIZADO:--analyze-repo https://github.com/a/b --review-package-code"* ]] || {
    print -r -- "no pasó la opción: $out"; return 1; }
  [[ $out != *"--install"* ]] || { print -r -- "instaló sin pedirlo: $out"; return 1; }
}
