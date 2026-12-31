# Pruebas de src/npm-guard/npm-guard.zsh: lo que cambia en la Terminal de la persona.
#
# npm, pnpm, bun, yarn y Python son simulados. Python anota con qué lo llaman, y así se ve qué se iba a revisar. Sale con
# $ANSWER, y con $OWN si es yarn_own.py, el que mira antes de las órdenes de yarn que no instalan nada. Si no se dice otra
# cosa, todo está bien: con 32 si se lo pidieron con --go-on-32, que no se anota, o si es de yarn, y con 0 si no. $SEEN es lo
# que la revisión de una orden de yarn, o de `corepack up`, deja para yarn_after.py, que hace lo que dice $AFTER; para
# yarn_scripts.py, que hace lo que dice $SCRIPTS, y para abrir el filtro de yarn 1. filter.py hace lo que dice $FILTER: si no
# dice nada, atiende hasta que se cierra su entrada.

# install_guard: la carpeta instalada, con un Python simulado, en $GUARD. Deja en $T/bin los programas simulados.
install_guard() {
  make_home
  GUARD="${T:A}/Mac Code Guard"
  mkdir -p "$GUARD/etc" "$GUARD/npm-guard" "$GUARD/lib"
  cp "$REPO/src/shell.zsh" "$GUARD"
  cp "$REPO/src/npm-guard/"{npm-guard.{py,zsh},filter.py} "$GUARD/npm-guard"
  cp "$REPO/src/npm-guard/"yarn{,_run,_order,_plan,_own,_brings,_after,_scripts,_installed,_published,_project}.py \
    "$GUARD/npm-guard"
  cp "$REPO/src/npm-guard/"{allow_list,in_force,workspaces,project,lockfiles,asked,answers,names,specs,options,yaml_text}.py \
    "$REPO/src/npm-guard/"{script_words,seals,trusted}.py "$GUARD/npm-guard"
  cp "$REPO/src/lib/"{config_readers,store,download,advice,tasks,wait_days,own_list}.py "$GUARD/lib"
  [[ ! -f $REPO/src/lib/npm_guard_state.py ]] || cp "$REPO/src/lib/npm_guard_state.py" "$GUARD/lib"
  script python '[ "${3##*/}" != npm_guard_state.py ] || exec /usr/bin/python3 "$@"
own=; [ "${3##*/}" = npm-guard.py ] || own="${3##*/} "
shift 3; said=$* good=0
case $said in
  *" --go-on-32 --"*) said="${said%% --go-on-32 --*} --${said#* --go-on-32 --}" good=32 ;;
  "yarn --words "*) good=32 ;;
esac
if [ "$own" = "filter.py " ]; then
  if [ "$1" = --explain ]; then echo explica >> "$LOG"; cat "$2" >&2; exit; fi
  if [ "$1" = --private ]; then
    echo "busca $3 $4 $5 $6 ${HTTPS_PROXY-}" >> "$LOG"
    [ "$(cat "$2")" != informe ] || echo "de $5" >&2
    exit
  fi
  [ -p /dev/stdin ] || echo "su entrada no es un tubo" >> "$LOG"
  report=$6
  echo "filtra $2 $4 $7 $8 ${HTTPS_PROXY-} ${NO_PROXY-}" >> "$LOG"
  eval "${FILTER:-echo informe > \"\$report\"; echo 4873; cat; echo cierra >> \"\$LOG\"}"
  exit
fi
echo "$own$said" >> "$LOG"
if [ "$own" = "yarn_after.py " ]; then eval "${AFTER:-:}"; exit; fi
if [ "$own" = "yarn_scripts.py " ]; then eval "${SCRIPTS:-:}"; exit; elif [ "$own" ]; then exit "${OWN:-32}"; fi
case $said in "yarn --words "*|corepack*) [ -z "$SEEN" ] || echo "$SEEN" ;; esac
exit "${ANSWER:-$good}"'
  print -r -- "$T/bin/python" > "$GUARD/etc/python"
  local program
  for program in npm npx pnpm pnpx pn pnx bun bunx yarn yarnpkg corepack; do
    script $program 'echo "${0##*/}($#)" >> "$LOG.real"; for a; do printf "<%s>" "$a"; done; echo; exit "${EXIT:-0}"'
  done
}

# person CÓDIGO [VARIABLE=VALOR…]: una Terminal nueva que carga la protección y corre CÓDIGO. Lo que va antes de
# «LOAD;» corre antes de cargarla. Deja lo que imprime en OUT, los errores en ERR y su código en CODE.
person() {
  local code=$1 load="source ${(qq)GUARD}/shell.zsh"
  shift
  [[ $code == *'LOAD;'* ]] || code="LOAD; $code"
  rm -f "$T/log" "$T/log.real"
  CODE=0
  env -i HOME="$T/home" PATH="$T/bin:/usr/bin:/bin" LOG="$T/log" "$@" \
    /bin/zsh -f -c "${code/LOAD;/$load;}" > "$T/out" 2> "$T/err" || CODE=$?
  OUT=$(<"$T/out") ERR=$(<"$T/err")
}
# copied CÓDIGO [VARIABLE=VALOR…]: como person, pero en la Terminal de un agente de programación, que no carga
# ~/.zshrc: empieza con una copia de las funciones que quedaron después de correr $BEFORE, sin variables y sin las que
# cumplen $LOST. Claude Code, por ejemplo, deja afuera las que empiezan con un solo _.
copied() {
  local code=$1
  shift
  person "${BEFORE:-:}; LOAD; for name in \${(k)functions}; do [[ \$name == ${LOST-_[^_]*} ]] || functions \$name; done"
  clean
  print -r -- "$OUT" > "$T/functions"
  rm -f "$T/log" "$T/log.real"
  CODE=0
  env -i HOME="$T/home" PATH="$T/bin:/usr/bin:/bin" LOG="$T/log" "$@" \
    /bin/zsh -f -c "source ${(qq)T}/functions; $code" > "$T/out" 2> "$T/err" || CODE=$?
  OUT=$(<"$T/out") ERR=$(<"$T/err")
}
checked() { REPLY=; [[ ! -e $T/log ]] || REPLY=$(<"$T/log"); print -r -- "$REPLY"; }
ran() { [[ ! -e $T/log.real ]] || print -r -- "$(<"$T/log.real")"; }
is() { [[ $1 == "$2" ]] || { print -r -- "Es «$1» y no «$2». OUT: $OUT ERR: $ERR"; return 1; }; }
clean() { is "$CODE" 0 && is "$ERR" ''; }

test_persistent_switch() {
  install_guard
  local data="$T/home/Library/Application Support/MacCodeGuard"
  mkdir -p "$data"
  print -r -- 'save-exact=true' > "$T/home/.npmrc"
  print -r -- '{}' > "$data/projects.json"
  print -r -- 'off' > "$data/browser-watch"
  person 'mcg npm-guard disable extra'
  is "$CODE" 2
  person 'mac-code-guard npm-guard disable'
  is "$CODE" 0
  [[ $OUT$ERR == *'Yarn 1'* ]]
  person 'npm() { print -r -- "$#|$2|$3|${npm_config_prefer_online-no}"; return 42; }; LOAD; npm i "" "a b"'
  is "$CODE|$OUT|$(checked)" '42|3||a b|no|'
  person 'mcg npm-guard status'
  [[ $OUT == *'npm-guard: apagado'* ]]
  is "$(<"$data/npm-guard-state")" off
  is "$(<"$T/home/.npmrc")|$(<"$data/projects.json")|$(<"$data/browser-watch")" 'save-exact=true|{}|off'
  person 'mcg npm-guard enable >/dev/null; npm i demo'
  is "$(checked)" 'npm --project --named -- demo'
  is "$(<"$data/npm-guard-state")" on
  is "$(<"$T/home/.npmrc")|$(<"$data/projects.json")|$(<"$data/browser-watch")" 'save-exact=true|{}|off'
  person 'mac-code-guard npm-guard estado' NPM_GUARD=off
  [[ $OUT == *'npm-guard: encendido'*'APAGADA'* ]]
}

test_disabled_yarn() {
  install_guard
  person 'mcg npm-guard disable >/dev/null; yarn add demo; corepack yarn add demo' ANSWER=96
  is "$CODE|$(checked)|$OUT" $'0||<add><demo>\n<yarn><add><demo>'
  person 'mcg npm-guard disable >/dev/null; yarn add demo; print -r -- "${+YARN_IGNORE_SCRIPTS}${+YARN_NPM_MINIMAL_AGE_GATE}${+COREPACK_ENV_FILE}${YARN_REGISTRY-unset}"' ANSWER=96
  is "$OUT" $'<add><demo>\n000unset'
}

test_switch_during_install() {
  install_guard
  held 'yarn() { mcg npm-guard disable >/dev/null; }; LOAD; yarn add a; yarn add b'
  is "$CODE" 0
  [[ $(checked) == *'yarn_scripts.py after'* && $(checked) != *'add b'* ]]
}

# --- Qué paquetes nombra cada línea ---

# lines: cada línea, y después de > lo que se revisa.
lines() {
  /bin/cat <<'LINES'
npm i -w app lodash>npm --project --named -- lodash
npm install>npm --project --
npm i -- -x>npm --project --named --as-is -- -x
npx demo ->npx --exec -- demo
npx -- true a>npx --exec -- true
npm i --node-options=--inspect a>npm --project --named --node-options=--inspect -- a
npm x demo ->npm --exec -- demo
echo x | bun ->
npm --en x demo>npm --exec -- demo
npx --en demo>npx --exec -- demo
npx --p=a b>npx --exec -- a
npm i --engine-s a>npm --project --named -- a
npm ci>npm --project --
npm i>npm --project --
npm add>npm --project --
npm it>npm --project --
npm cit>npm --project --
npm clean-install --prefix web>npm --project --folder=web --exact --
npm ci a>npm --project --
npm ci --dry-run>npm --project --
npm ci --dry>npm --project --
npm installCi>npm --project --
npm --silent install --no-audit>npm --project --
npm install -g>
npm install --global=false>npm --project --
npm install --location=global>
npm i --location global a>npm --folder=/ -- a
npm i --location=project a>npm --project --named -- a
npm install --help>
npm i -h a>npm -- a
npm i --no-workspaces>npm --project --no-workspaces --
npm i --workspaces=false>npm --project --no-workspaces --
npm i --workspaces false>npm --project --no-workspaces --
npm i --workspaces>npm --project --
npm i --ignore-scripts>npm --project --ignore-scripts --
npm i --ignore-scripts=true a>npm --project --named --ignore-scripts -- a
npm i --ignore-scripts true>npm --project --ignore-scripts --
npm i --ignore-scripts false>npm --project --ignore-scripts=false --
npm i --ignore-scripts=false>npm --project --ignore-scripts=false --
npm i --ignore-scripts --no-ignore-scripts>npm --project --ignore-scripts=false --
npm i --ignore-scripts --ignore-scripts=false a>npm --project --named --ignore-scripts=false -- a
npm i --no-ignore a>npm --project --named --ignore-scripts=false -- a
npm i -no-ignore-scripts>npm --project --ignore-scripts=false --
npm i --NO-ignore-scripts>npm --project --ignore-scripts=false --
npm i --no-ignore-scripts false>npm --project --ignore-scripts --
npm i --no-no-ignore-scripts>npm --project --ignore-scripts --
npm i --ig>npm --project --ignore-scripts --
npm i --no-strict-allow-scripts a>npm --project --named --strict-allow-scripts=false -- a
npm i --strict-allow-scripts=false>npm --project --strict-allow-scripts=false --
npm i --dangerously-allow-all-scripts>npm --project --dangerously-allow-all-scripts=true --
npm i --allow-scripts a b>npm --project --named --allow-scripts=a -- b
npm i --script-shell ./x>npm --project --script-shell=./x --
npm i --no-package-lock>npm --project --package-lock=false --
npm i --package-lock=false>npm --project --package-lock=false --
npm i --package-lock false>npm --project --package-lock=false --
npm i --package-lock>npm --project --package-lock=true --
npm i --no-shr>npm --project --shrinkwrap=false --
npm i --before=2030-01-01 a>npm --project --named --before=2030-01-01 -- a
npm i --userconfig ./x>npm --project --userconfig=./x --
npm i --userc=./x a>npm --project --named --userconfig=./x -- a
npm i --min-release-age=100000000000000 a>npm --project --named --min-age=100000000000000 -- a
npm i --help false>npm --project --
npm i -h false>npm --project --
npm i --no-help>npm --project --
npm i --help --no-usage>npm --project --
npm i --help --usage=false>npm --project --
npm i --no-global>npm --project --
npm i --global false>npm --project --
npm i -g --local>npm --project --
npm i --global --no-global>npm --project --
npm i --no-global --global>npm --project --
npm i --location=global --location=project>npm --project --
npm i --no-workspaces=false>npm --project --
npm i -fC web>npm --project --folder=web --exact --
npm i -gf a>npm --folder=/ -- a
npm i -ws a>npm --project --named -- a
npm i --prefi=web>npm --project --folder=web --exact --
npm i --prefix=~/web>npm --project --folder=~/web --exact --
npm install --no-cache a>npm --project --named -- a
npm --no-cache i a>npm --project --named -- a
npm ci --no-cache --omit=dev>npm --project --
npm i --no-cache false a>npm --project --named -- a
npm i --no-proxy --no-https-proxy a>npm --project --named -- a
npm i --no-min-release-age=0 a>npm --project --named --min-age=0 -- a
npm i --no-min-release-age=9 a>npm --project --named --min-age=9 -- a
npm i a --no-name>npm --project --named -- a
npm i --node-options --max-old-space-size=4096>npm --project --node-options=--max-old-space-size=4096 --
npm i --node-options --inspect a>npm --project --named --node-options=--inspect -- a
npm i --optional=null --production=null a>npm --project --named -- a
npm i --optional=null --color always a>npm --project --named -- a
npm i -yq a>npm --project --named -- a
npx --no-cache a>npx --exec -- a
npx --no-cache a --package=b>npx --exec -- b
npx --node-options --max-old-space-size=4096 a>npx --exec --node-options=--max-old-space-size=4096 -- a
npx --no-min-release-age=0 a>npx --exec --min-age=0 -- a
npx --optional=null a>npx --exec -- a
npx --yes=null a>npx --exec -- a
npx -yq a>npx --exec -- a
npx -qy a>npx --exec -- a
npx -yq a --package=b>npx --exec -- b
npx -yq --package=b a>npx --exec -- b
npm i --prefix>npm --project --as-is --
npm x -package=a b>npm --exec -- a
npx --no-color a --package=b>npx --exec -- b
npx --no-install a --package=b>npx --exec -- a
npx --npm x a>npx --exec -- a
npm i --color=always --yes=true --save=false --arch=x64>npm --project --
npx --no-ignore-scripts true a>npx --exec --ignore-scripts=false -- a
npm i --no-ignore-scripts --ignore-scripts>npm --project --ignore-scripts --
npm i --ignore-pnpmfile>npm --project --
npm i --tag>npm --project --as-is --
npm i -->npm --project --as-is --
npm update>
npm run i lodash>
npm install a b@2 -D @x/y>npm --project --named -- a b@2 @x/y
npm add --save-dev --tag beta a>npm --project --named --tag=beta -- a
npm i a --tag=beta --registry=https://x>npm --project --named --tag=beta --registry=https://x -- a
npx --tag beta a>npx --exec --tag=beta -- a
npm i -- a --tag=beta>npm --project --named --as-is -- a --tag=beta
pnpm add --tag beta a>pnpm --project --named --tag=beta -- a
bun add --tag=beta a>bun --project --named -- a
npm i -- a>npm --project --named --as-is -- a
npm i -p a>npm --project --named -- a
npm it a>npm --project --named -- a
npm --silent i a>npm --project --named -- a
npm --prefix web -g i a>npm --folder=/ -- a
npm i --prefix web a>npm --project --named --folder=web --exact -- a
npm i --prefix=web a>npm --project --named --folder=web --exact -- a
npm i -C web a>npm --project --named --folder=web --exact -- a
npm i -g a>npm --folder=/ -- a
npm i a --global>npm --folder=/ -- a
npm i --global --prefix web a>npm --folder=/ -- a
npm --registry=https://x i a>npm --project --named --registry=https://x -- a
npm i --registry=https://x --registry https://y a>npm --project --named --registry=https://y -- a
npm i --@x:registry=https://x --registry=https://y a>npm --project --named --@x:registry=https://x --registry=https://y -- a
npm -w i test a>
npm --init-license MIT --fetch-retry-factor 3 i a --script-shell sh>npm --project --named --script-shell=sh -- a
npm i --yes a --color b>npm --project --named -- a b
npm exec a b>npm --exec -- a
npm exec -- a b>npm --exec -- a
npm x --package=a -- b c>npm --exec -- a
npm x --package a --package b c>npm --exec -- a b
npm x -c 'a b'>npm --exec --
npm exec>npm --exec --
npm exec -p a b>npm --exec -- a
npm x -p -- a b>npm --exec -- a
npm exec a --package=b>npm --exec -- b
npm x a b --package c -c d>npm --exec -- c
npm exec -- a --package=b>npm --exec -- a
npm --color always i a>npm --project --named -- a
npm --yes true --global false i a>npm --project --named -- a
npm --global true i a>npm --folder=/ -- a
npm --browser firefox i a>npm --project --named -- a
npm --brow firefox x a>npm --exec -- a
npx --brow firefox a>npx --exec -- a
npm --regist https://x i a>npm --project --named --registry=https://x -- a
npm --reg https://x i a>npm --project --named --registry=https://x -- a
npm i -- a --registry=https://x>npm --project --named --as-is -- a --registry=https://x
npm exec a -- --registry=https://x>npm --exec -- a
npx a --registry=https://x>npx --exec -- a
npx --registry https://x a>npx --exec --registry=https://x -- a
npm --regist e i a>npm --project --named --registry=e -- a
npm i --yes true --color always --browser firefox a>npm --project --named -- a
npm i --save-dev always>npm --project --named -- always
npm i a --browser>npm --project --named --as-is -- a
npm i a --color>npm --project --named -- a
npm i a --tag>npm --project --named --as-is -- a
npm exe a>npm --exec -- a
npm crea vite>npm --exec --init -- vite
npm inni vite>npm --exec --init -- vite
npm installTest a>npm --project --named -- a
npm install-t a>npm --project --named -- a
npm ex a>
npm install-c a>
npm no-existe i a>
npm i --min-release-age=0 a>npm --project --named --min-age=0 -- a
npm --min-release-age 3 i a>npm --project --named --min-age=3 -- a
npm i --minimum-release-age=0 a>npm --project --named -- a
npm i -- --min-release-age=0 a>npm --project --named --as-is -- --min-release-age=0 a
npm create vite mi-app>npm --exec --init -- vite
npm create vite --package=a>npm --exec --init -- vite
npm i a --package=b>npm --project --named -- a
npm init>npm --exec --init --
npm init -y>npm --exec --init --
npm i a --scope=@x>npm --project --named --scope=@x -- a
npm i --scope @x a>npm --project --named --scope=@x -- a
npx --scope=@x a>npx --exec --scope=@x -- a
npm i a --save-bundle>npm --project --named --save-bundle=true -- a
npm i a -B>npm --project --named --save-bundle=true -- a
npm i a --no-save-bundle>npm --project --named --save-bundle=false -- a
npx --min-release-age=0 a>npx --exec --min-age=0 -- a
npx a --package=b>npx --exec -- a
npx -p a b>npx --exec -- a
npx -p=a b>npx --exec -- a
npx --yes true>npx --exec -- true
npx -p a -p b c>npx --exec -- a b
npx --yes a b>npx --exec -- a
npx -- a b>npx --exec -- a
npx>npx --exec --
npx -c 'a b'>npx --exec --
pnpm add a b>pnpm --project --named -- a b
pnpm add -w a>pnpm --project --named -- a
pnpm i a>pnpm --project --named -- a
pnpm install>pnpm --project --
pnpm i --frozen-lockfile>pnpm --project --
pnpm ci>pnpm --project --
pnpm it>pnpm --project --
pnpm recursive install>pnpm --project --
pnpm m add a>pnpm --project --named -- a
pnpm -r i>pnpm --project --
pnpm --node-options x install>pnpm --project --node-options=x --
pnpm --node-options x add a>pnpm --project --named --node-options=x -- a
pnpm --node-options x --foo y i>pnpm --project --node-options=x --
pnpm --foo x add a>pnpm --project --named -- a
pnpm --silent dev>
pnpm --silent run i>
pnpm -r exec add a>
pnpm --filter web dev add a>
pnpm --reporter=silent dev add a>
pnpm --node-options x run i>
pnpm dev i>
pnpm install -g>
pnpm install --ignore-scripts --ignore-pnpmfile>pnpm --project --ignore-scripts --ignore-pnpmfile --
pnpm add a --ignore-pnpmfile>pnpm --project --named --ignore-pnpmfile -- a
pnpm install --ignore-pnpmfile --ignore-pnpmfile=false>pnpm --project --
pnpm install --ignore-pnpmfile --no-ignore-pnpmfile>pnpm --project --
pnpm install --no-ignore-scripts>pnpm --project --ignore-scripts=false --
pnpm install --config.ignore-scripts=false>pnpm --project --ignore-scripts=false --as-is --
pnpm install --config.ignoreScripts=true>pnpm --project --ignore-scripts --as-is --
pnpm install --config.dangerouslyAllowAllBuilds=true>pnpm --project --dangerously-allow-all-builds=true --
pnpm install --pnpmfile=./x.cjs>pnpm --project --pnpmfile=./x.cjs --
pnpm install --no-lockfile>pnpm --project --lockfile=false --
pnpm install --lockfile-dir ../x>pnpm --project --lockfile-dir=../x --
pnpm install --help=false>pnpm --project --
pnpm install --no-frozen-lockfile>pnpm --project --
pnpm -rC web install>pnpm --project --folder=web --
pnpm -rCweb install>pnpm --project --folder=web --
pnpm -C=web install>pnpm --project --folder=web --
pnpm --filter web install -C dir>pnpm --project --folder=dir --
pnpm --filter web add a>pnpm --project --named -- a
pnpm -F web -C dir add a>pnpm --project --named --folder=dir -- a
pnpm add --dir=dir a>pnpm --project --named --folder=dir -- a
pnpm --prefix web install>pnpm --project --folder=web --
pnpm install --prefix web>pnpm --project --folder=web --
pnpm add --prefix=web a>pnpm --project --named --folder=web -- a
pnpm --prefix web -C dir install>pnpm --project --folder=dir --
pnpm --dir=dir --prefix=web install>pnpm --project --folder=dir --
pnpm --store x add a>pnpm --project --named -- a
bun add --prefix=web a>bun --project --named -- a
pnpm add -g a>pnpm -- a
pnpm add --registry https://x a>pnpm --project --named --registry=https://x -- a
pnpm -w add a>pnpm --project --named -- a
pnpm dlx a b>pnpm --exec -- a
pnpm --package=a dlx b>pnpm --exec -- a
pnpm create vite x>pnpm --exec --init -- vite
pnpm dlx -p a b>pnpm --exec -- a
pnpm dlx -p -- a b>pnpm --exec -- a
pnpx --package a b>pnpm --exec -- a
pnpm dlx a --package=b>pnpm --exec -- a
pnpm add --cpu x64 arm64 --os darwin linux win32 --libc glibc musl a>pnpm --project --named -- a
pnpm add --cpu x64 a>pnpm --project --named -- a
pnpm add --config.minimumReleaseAge=0 a>pnpm --project --named --min-age=0 -- a
pnpm --config.minimum-release-age=0 add a>pnpm --project --named --min-age=0 -- a
pnpm add --minimum-release-age 60 a>pnpm --project --named --min-age=60 -- a
pnpm dlx --minimum-release-age=0 a>pnpm --exec --min-age=0 -- a
pnpm run add a>
pnpx a b>pnpm --exec -- a
pn add a b>pnpm --project --named -- a b
pn install --prefix web>pnpm --project --folder=web --
pn dlx a b>pnpm --exec -- a
pn run add a>
pnx a b>pnpm --exec -- a
pnx --package a b>pnpm --exec -- a
bun add -d a>bun --project --named -- a
bun --cwd web a a>bun --project --named --folder=web -- a
bun add --cwd=web --registry=https://x a>bun --project --named --registry=https://x --folder=web -- a
bun install>bun --project --
bun i>bun --project --
bun ci>bun --project --
bun install --cwd web>bun --project --folder=web --
bun install -g>
bun add --global a>bun -- a
bun add --location=global a>bun -- a
bun install --ignore-scripts>bun --project --ignore-scripts --
bun install -h>
bun>
bun x a b>bun --exec -- a
bun create vite x>bun --exec --init -- vite
bun run x a>
bun x.ts a>
bunx --bun a b>bun --exec -- a
bunx -p a b>bun --exec -- a
bun x --package a b>bun --exec -- a
bun x -p a -p b c>bun --exec -- a b
bun -c otro.toml add a>bun --project --named --config=otro.toml -- a
bun install --no-ignore-scripts>bun --project --ignore-scripts=false --
bun add --minimum-release-age=0 a>bun --project --named --min-age=0 -- a
bun add --minimum-release-age 0 a>bun --project --named --min-age=0 -- a
yarn>yarn --words --
yarn install --frozen-lockfile>yarn --words -- install --frozen-lockfile
yarn add -D a@^1 --cwd web>yarn --words -- add -D a@^1 --cwd web
yarn -s add a>yarn --words -- -s add a
yarn --json>yarn --words -- --json
yarn remove a>yarn --words -- remove a
yarn up a>yarn --words -- up a
yarn upgrade a@^1>yarn --words -- upgrade a@^1
yarn upgrade-interactive>yarn --words -- upgrade-interactive
yarn upgradeInteractive>yarn --words -- upgradeInteractive
yarn import>yarn --words -- import
yarn dedupe>yarn --words -- dedupe
yarn rebuild>yarn --words -- rebuild
yarn unplug a>yarn --words -- unplug a
yarn create vite app>yarn --words -- create vite app
yarn dlx a b>yarn --words -- dlx a b
yarn workspace app add a>yarn --words -- workspace app add a
yarn workspace app workspace b add a>yarn --words -- workspace app workspace b add a
yarnpkg add a>yarn --words -- add a
yarn --cwd web dev>yarn_own.py yarn --cwd web dev
yarn -s highest dedupe>yarn_own.py yarn -s highest dedupe
yarn --json -s highest --no-check dedupe>yarn_own.py yarn --json -s highest --no-check dedupe
yarn -s dedupe>yarn --words -- -s dedupe
yarn -p a dlx b>yarn_own.py yarn -p a dlx b
yarn -- a/b add x>yarn_own.py yarn -- a/b add x
yarn --help=x add a>yarn_own.py yarn --help=x add a
yarn -hs add a>yarn_own.py yarn -hs add a
yarn --silent=add x>yarn_own.py yarn --silent=add x
yarn workspace -- app add a>yarn_own.py yarn workspace -- app add a
yarn workspace -s app dev>yarn_own.py yarn workspace -s app dev
yarn plugin import ./a.js>yarn_own.py yarn plugin import ./a.js
yarn --mutex file add a>yarn_own.py yarn --mutex file add a
yarn ./web add a>yarn_own.py yarn ./web add a
yarn global add a>yarn_own.py yarn global add a
yarn init -2>yarn_own.py yarn init -2
yarn set version stable>yarn_own.py yarn set version stable
yarn link>yarn_own.py yarn link
yarn version>yarn_own.py yarn version
yarn workspace app>yarn_own.py yarn workspace app
yarn workspace app dev>yarn_own.py yarn workspace app dev
yarn workspaces foreach -A add a>yarn_own.py yarn workspaces foreach -A add a
yarn workspaces run dev>yarn_own.py yarn workspaces run dev
yarn workspaces list>
yarn --version>
yarn -v>
yarn --help>
yarn dev>
yarn dev --cwd x add>
yarn -s --offline dev>
yarn run add a>
yarn node x.js>
yarn why a>
yarn build:prod>
corepack yarn>yarn --words --by=corepack --
corepack yarn add a>yarn --words --by=corepack -- add a
corepack yarnpkg add a>yarn --words --by=corepack -- add a
corepack yarn@ add a>yarn --words --by=corepack -- add a
corepack yarn@4.12.0 add a>yarn --words --by=corepack@4.12.0 -- add a
corepack yarn@1.22.22+sha512.aB0 dlx a>yarn --words --by=corepack@1.22.22+sha512.aB0 -- dlx a
corepack 'yarn@^3 || ~4.1' add a>yarn --words --by=corepack@^3 || ~4.1 -- add a
corepack yarn@stable>yarn --words --by=corepack@stable --
corepack yarn dev>
corepack yarn@4 dev --cwd x>
corepack yarn@2.4.3 dev>yarn_own.py corepack@2.4.3 dev
corepack 'yarn@^2' dev>yarn_own.py corepack@^2 dev
corepack yarn --cwd web dev>yarn_own.py corepack --cwd web dev
corepack npm i a>npm --project --named --by=corepack -- a
corepack npm@10 ci>npm --project --by=corepack@10 --
corepack npm run x>
corepack npx -y a b>npx --exec --by=corepack -- a
corepack pnpm add a>pnpm --project --named --by=corepack -- a
corepack pnpm@9 install>pnpm --project --by=corepack@9 --
corepack pnpm dlx a>pnpm --exec --by=corepack -- a
corepack pnpx a>pnpm --exec --by=corepack -- a
corepack pnpm dev>
corepack use yarn@4.12.0>yarn --words --by=corepack@4.12.0 -- install --
corepack use yarn>yarn --words --by=corepack@* -- install --
corepack use pnpm@11>pnpm --project --as-is --by=corepack@11 --
corepack use npm>npm --project --as-is --by=corepack@* --
corepack up>corepack --project --as-is --
corepack>
corepack -h>
corepack --version>
corepack use>
corepack use --help>
corepack up -h>
corepack enable>
corepack enable --install-directory x yarn>
corepack disable yarn>
corepack install>
corepack install -g yarn@4>
corepack prepare yarn@4.12.0 --activate>
corepack pack -o x.tgz yarn@4>
corepack hydrate x.tgz>
corepack cache clean>
LINES
}

test_specs_parsing() {
  install_guard
  local line wanted
  while IFS='>' read -r line wanted; do
    [[ -n $line ]] || continue
    person "$line"
    is "$line:$ERR" "$line:"
    clean
    is "$line:$(checked)" "$line:$wanted"
    is "$(ran | wc -l | tr -d ' ')" 1
  done < <(lines)
}

# refused CONSEJO LÍNEA…: cada una es ORDEN>OPCIÓN. No se instala nada, y se dice cómo escribir esa opción.
refused() {
  local advice=$1 line
  shift
  for line; do
    person "${line%%>*}"
    is "$line|$CODE|$(checked)$(ran)" "$line|1|"
    is "$line|$ERR" "$line|npm-guard: no se entiende «${line#*>}» en esta orden, así que no se instaló nada. ${advice//OPCIÓN/${line#*>}}"
  done
}

# corepack descarga y corre cualquier programa que se le pida por su dirección: lo que no está en la lista no sigue
test_order_of_corepack_that_is_not_understood() {
  install_guard
  local advice line start='Después de corepack va el gestor, como en corepack yarn add x, o una de sus órdenes, como en '
  start+='corepack enable.'
  for advice line in \
    $start 'foo>foo' $start 'foo@https://ana:CLAVE@h.example/x.js>foo@…' $start '@a/b>@…' $start 'bun add a>bun' \
    $start 'foo%3FCLAVE>foo%…' \
    $start 'Yarn add a>Yarn' $start '--cwd x yarn add a>--cwd' $start '-- yarn add a>--' $start '-h yarn add a>-h' \
    $start '--version use yarn>--version' $start '--x=https://ana:CLAVE@h.example>--x=…' $start "$'yarn\n' add a>yarn\\n" \
    $start "'' add a>''" \
    'Escribe una versión, como en yarn@4.12.0.' 'yarn@https://ana:CLAVE@h.example/x.js add a>yarn@…' \
    'Escribe una versión, como en yarn@4.12.0.' 'npm@file:x ci>npm@…' \
    'Escribe una versión, como en yarn@4.12.0.' 'use yarn@https://h.example/x.js>yarn@…' \
    $start 'use foo@https://h.example/x.js>foo@…' $start 'use foo>foo' $start 'use yarnpkg@4>yarnpkg@…' $start 'use npx>npx' \
    'Quítala, y repite la orden.' 'use yarn a>a' 'Quítala, y repite la orden.' 'use --x yarn>--x' \
    'Quítala, y repite la orden.' 'use yarn --help>--help' 'Quítala, y repite la orden.' 'use -- yarn>--' \
    'Quítala, y repite la orden.' 'up yarn>yarn' 'Quítala, y repite la orden.' 'up --x=CLAVE@a>--x=…' \
    'Quítala, y repite la orden.' 'use yarn https://ana:CLAVE@h.example>https:…'; do
    person "corepack ${line%%>*}"
    is "$line|$CODE|$(checked)$(ran)" "$line|1|"
    is "$line|$ERR" "$line|npm-guard: no se entiende «${line#*>}» en esta orden, así que no se corrió nada. $advice"
  done
  # Lo que sigue al gestor lo lee como siempre
  person 'corepack npm i --tag --ignore-scripts=false'
  start='npm-guard: no se entiende «--tag» en esta orden, así que no se instaló nada. Escribe su valor con un =, como en '
  is "$CODE|$ERR|$(ran)" "1|$start--tag=valor.|"
}

# Según la opción, npm toma lo que sigue como su valor, como otra opción o como un paquete.
test_order_that_is_not_understood() {
  install_guard
  local name line
  refused 'Escribe su valor con un =, como en OPCIÓN=valor.' 'npm i --tag --ignore-scripts=false>--tag' \
    'npm i a --git --no-ignore-scripts>--git' 'npm i --browser --global>--browser' 'npm i --prefix -- a>--prefix' 'npm i --cache -g>--cache' \
    'npm ci --before --ignore-scripts>--before' 'npm x --package --yes a>--package' 'npx -p --yes a>-p' 'npx --p -y a>--p' 'npx -p>-p' 'npm x demo --package>--package' 'npm --tag --y>--tag' \
    'npx --browser firefox a>--browser' 'npx --browser a>--browser' 'npx -browser evil demo>-browser' 'npx -browser evil>-browser' 'npx ---browser evil demo>---browser' 'npx --node-options --inspect a>--node-options' 'npm i --node-options -- a>--node-options' 'pnpm add --dir --ignore-scripts a>--dir' 'pnpm i --prefix --ignore-scripts>--prefix'
  refused 'Quítala, y repite la orden.' 'npm i --no-node-options --ignore-scripts>--no-node-options' 'npm i --no-registry=evil>--no-registry' \
    'npx --no-name x a>--no-name' 'npm i --no-browser a>--no-browser' 'npm i --no-omit dev>--no-omit' 'npm i --no-cache=evil>--no-cache' 'npm i --no-cache= a>--no-cache' \
    'npm i --no-proxy null a>--no-proxy' 'npm --no-cert v i a>--no-cert' 'npm x a --no-package>--no-package' \
    'npm ci --- --ignore-scripts>---' 'npx --- demo>---' 'npx --=demo>--=demo' 'npm x --=demo>--=demo' 'npm install --=x>--=x' 'npm --=install demo>--=install' 'npm i -=x>-=x' \
    'npx --no-=demo>--no-=demo' 'npm x --no-=demo>--no-=demo' 'npm install --no-=x>--no-=x' 'npm --NO-=install demo>--NO-=install' \
    'npm ci --foo=-- --ignore-scripts>--foo=--' 'npm ci --tag=-- --ignore-scripts>--tag=--' \
    'npx --scope=--package=evil demo>--scope=--package=evil' 'npm ci --ignore-scripts --tag=--no-ignore-scripts>--tag=--no-ignore-scripts' \
    'npx --package=-g a>--package=-g' 'pnpm add --dir=--ignore-scripts=false a>--dir=--ignore-scripts=false' 'npx --foo=--- a>--foo=---'
  # Con lo demás, cada gestor entiende otra espera, y el ✓ sería de una versión que no se instala. Sin tapar la salida, un
  # espacio es « ».
  for name in ' ' '' x true false null -1 1.5 0x5 7d 1e1 +3 3, 1_000 ' 5' 1000000000000000 ٣; do
    refused 'Escribe solo un número entero.' "npm i --min-release-age='$name' a>--min-release-age" "npm --min-release-age='$name' ci>--min-release-age" \
      "npx --min-release-age='$name' a>--min-release-age" "npm create --min-release-age='$name' x>--min-release-age" \
      "pnpm add --minimum-release-age='$name' a>--minimum-release-age" "pnpm i --config.minimumReleaseAge='$name'>--config.minimumReleaseAge" \
      "pnpm dlx --minimum-release-age='$name' a>--minimum-release-age" "bun add --minimum-release-age='$name' a>--minimum-release-age" \
      "bun i --minimum-release-age='$name'>--minimum-release-age"
  done
  for name in '' ' 5' '=false' ' false' '=true' ' true' '=null' '=' ' --save-exact'; do
    refused 'Escribe solo un número entero.' "npm i --no-min-release-age$name a>--no-min-release-age" "npx --no-min-release-age$name a>--no-min-release-age" \
      "npm i --no-no-min-release-age$name a>--no-no-min-release-age" "npm --no-min-release-age$name ci>--no-min-release-age"
  done
  refused 'Escribe solo un número entero.' 'npm i --min-release-age demo>--min-release-age' 'npm i demo --min-release-age>--min-release-age' 'npm i a --min-release-age null>--min-release-age' \
    'npm i --min-release-age false a>--min-release-age' 'pnpm add --minimum-release-age demo>--minimum-release-age' 'pnpm add --no-minimum-release-age demo>--no-minimum-release-age' \
    'bun add demo --minimum-release-age>--minimum-release-age' 'npm i --min-release-age --save-exact a>--min-release-age'
  refused 'Si es parte de una opción, quita el espacio, como en -g.' 'npm install - demo>-' 'npm i - g demo>-' 'npm i demo ->-' 'npx - demo>-' 'npm x - demo>-' 'npm create - x>-' 'pnpm add - demo>-' \
    'bunx - demo>-'
  for name in cert ca key cpu libc cidr diff name orgs noproxy node-options allow-scripts min-release-age-exclude _auth; do
    refused 'Quítala, y repite la orden.' "npm --no-$name=v i a>--no-$name" "npx --no-$name=v a>--no-$name"
  done
  refused 'Va sola, sin un valor.' 'npm i --save=evil>--save' 'npm i -D=evil>-D' 'npm i --save-d=evil a>--save-d' 'npm --save=foo i a>--save' \
    'npm --silent=install>--silent' 'npm i --readon=evil>--readon' 'npm i --global=0>--global' 'npm i --save= a>--save' \
    'npm i --ignore-scripts=1 a>--ignore-scripts' 'npm i --no-ignore-scripts=x>--no-ignore-scripts' \
    'npm i --no-save=evil>--no-save' 'npm i --no-foo=evil>--no-foo' 'npm i --silent=true a>--silent' 'npm i -yd=false>-d' \
    'npm i -s true>-s' 'npx --verbose=true a>--verbose' 'npx --yes=a --package=b c>--yes' 'npx --save=null a>--save' \
    'npx -y null a>-y' 'npm x --yes null a>--yes' 'npx --no-optional null a>--no-optional' 'npx --opti null a>--opti' 'npm i --ws null a>--ws' \
    'npx --no null a>--no' 'npm x -yy null a>-y' 'npx --no-color always a>--no-color' 'npx --colo always a>--colo' \
    'npm i -g=false>-g' 'npm i --help=false>--help' 'npx -D=true a>-D' 'npm i --no-silent=x a>--no-silent' \
    'npm --NO-s=install demo>--NO-s' 'npm i --NO-s=true demo>--NO-s' 'npx --NO-d=evil demo>--NO-d' 'npm i --No-D=evil>--No-D' 'npm i --NO-foo=evil>--NO-foo' 'npm i --no-no-=x>--no-no-' \
    'npm --save=-- i a>--save'
  # Puede ser una dirección con su contraseña
  refused 'Quítala, y repite la orden.' 'npm i --no-registry=https://ana:CLAVE@h.example>--no-registry' \
    'npx --=https://ana:CLAVE@h.example/x>--' 'pnpm add --registry=--https://ana:CLAVE@h.example>--registry' \
    'npx "--=https://h.example/x?token=CLAVE">--' 'npx "--=https://h.example/x#key=CLAVE">--' \
    'npx --=https://h.example/x%3Ftoken=CLAVE>--' 'npm i --no-registry=https://h.example/x%23CLAVE>--no-registry'
  refused 'Escribe cada letra por separado.' 'npx -yp a b>-yp' 'npx -yc x>-yc' 'npx -yq=a b>-yq' 'npx -yq true a>-yq' 'npx -qy null a>-qy'
  for line in 'npm run x --tag --y' 'npm publish --tag --y' 'npm --no-cache run x' 'pnpm test --dir --y' 'bun run --cwd --y'; do
    person $line
    clean
    is "$line|$(checked)" "$line|"
  done
}

test_options_with_their_value_in_the_next_word() {  # de `--help` de pnpm 12.30.1 y bun 1.4.5
  install_guard
  local option
  for option in env-file npmrc-auth-file workspace-packages https-proxy http-proxy no-proxy test-pattern \
    changed-files-ignore-pattern user-agent merge-git-branch-lockfiles-branch-pattern fetch-warn-timeout-ms \
    fetch-min-speed-ki-bps pnpr-server; do
    person "pnpm --$option x add a; pnpm add --$option x a"
    is "$option|$(checked)" "$option|"$'pnpm --project --named -- a\npnpm --project --named -- a'
  done
  for option in config catalog libc minimum-release-age-excludes; do
    person "bun --$option x add a; bun add --$option x a"
    is "$option|${$(checked)// --$option=x/}" "$option|"$'bun --project --named -- a\nbun --project --named -- a'
  done
}

test_strange_arguments_are_one_package() {
  install_guard
  script python 'shift 3; for a; do printf "<%s>" "$a" >> "$LOG"; done; exit 32'
  person "npm i 'a b' '' \$'c\\nd' '*'"
  clean
  is "$(checked)" $'<npm><--project><--named><--go-on-32><--><a b><c\nd><*>'
}

test_without_the_code_of_the_project() {  # la persona eligió «c»: al final de la orden, para que gane
  install_guard
  local line
  for line in 'npm install>install --ignore-scripts' 'npm i a -D>i a -D --ignore-scripts' \
    'npm ci --ignore-scripts=false>ci --ignore-scripts=false --ignore-scripts' \
    'pnpm install>install --ignore-scripts --ignore-pnpmfile' 'pnpm add a --ignore-scripts>add a --ignore-scripts --ignore-pnpmfile' \
    'pnpm i --ignore-pnpmfile>i --ignore-pnpmfile --ignore-scripts' \
    'pn install>install --ignore-scripts --ignore-pnpmfile' 'pn i --ignore-scripts>i --ignore-scripts --ignore-pnpmfile' 'bun install>install --ignore-scripts'; do
    person "${line%%>*}" ANSWER=10
    clean
    is "$line:${${OUT//></ }//[<>]/}" "$line:${line#*>}"
  done
  person 'npm install' ANSWER=10 EXIT=5
  is "$CODE" 5
}

# Lo que le cambia yarn_plan.py a la orden: le quita --no-time-gate, le pone una variable o le agrega una opción
test_what_changes_in_the_order_of_yarn() {
  install_guard
  local program code line wanted option
  for program in yarn yarnpkg; do
    script $program 'echo "${0##*/} ${YARN_NPM_MINIMAL_AGE_GATE-no} ${YARN_IGNORE_SCRIPTS-no} $*"; exit "${EXIT:-0}"'
  done
  for code line wanted in \
    32 'add a --no-time-gate' 'no no add a --no-time-gate' 33 'add --no-time-gate a' 'no no add a' \
    33 --no-time-gate 'no no ' 33 'add a -- --no-time-gate' 'no no add a -- --no-time-gate' \
    35 'add a --no-time-gate' '0 no add a' 36 'install --offline' 'no true install --offline' 36 '' 'no true ' \
    37 'add a --no-time-gate' 'no true add a' 40 install 'no no install --mode=skip-build' 40 '' 'no no --mode=skip-build' \
    43 'add --no-time-gate a' '0 no add a --mode=skip-build' 44 install 'no no install --skip-builds' \
    45 'install --no-time-gate' 'no no install --skip-builds' \
    33 'add --no-time-gate a --no-time-gate' 'no no add a' 33 '--no-time-gate --no-time-gate' 'no no ' \
    33 'add --no-time-gate a --no-time-gate -- --no-time-gate' 'no no add a -- --no-time-gate'; do
    for program in yarn yarnpkg; do
      person "$program $line; print -r -- \$? \${YARN_IGNORE_SCRIPTS-nada} \${YARN_NPM_MINIMAL_AGE_GATE-nada}" \
        OWN=3 ANSWER=$code EXIT=3
      is "$code $line|$ERR|$OUT" "$code $line||$program $wanted"$'\n3 nada nada'
    done
  done
  for code in 0 1 2 10 31 64 95 97 99 101 128 130 139 142; do
    person 'yarn add a' ANSWER=$code
    is "$code|$CODE|$OUT" "$code|1|"
  done
  # Lo que haya puesto la persona queda como estaba
  person 'export YARN_IGNORE_SCRIPTS=mía; yarn; /usr/bin/env | /usr/bin/grep YARN_' ANSWER=36
  is "$OUT" $'yarn no true \nYARN_IGNORE_SCRIPTS=mía'
  for option in ksh_arrays sh_word_split no_unset err_return err_exit posix_builtins posix_identifiers no_global_export \
    warn_create_global warn_nested_var all_export typeset_silent sh_glob glob_subst null_glob no_function_argzero; do
    person "setopt $option; LOAD; yarn add 'a b' '' '*' --no-time-gate; print -r -- \${YARN_NPM_MINIMAL_AGE_GATE-nada}
yarn dev 'a b' '*'" ANSWER=43
    is "$option|$CODE|$ERR|$OUT" "$option|0||yarn 0 no add a b  * --mode=skip-build"$'\nnada\nyarn no no dev a b *'
    is "$option|$(checked)" "$option|yarn --words -- add a b  * --no-time-gate"
  done
}

# Lo que se le cambia a la orden va después del gestor: antes, sería de corepack
test_what_changes_in_the_order_of_corepack() {
  install_guard
  local code line wanted option
  script corepack 'echo "${YARN_NPM_MINIMAL_AGE_GATE-no} ${YARN_IGNORE_SCRIPTS-no} ${npm_config_prefer_online-no} $*"
exit "${EXIT:-0}"'
  for code line wanted in \
    32 'yarn add a' 'no no no yarn add a' 33 'yarn@4 add --no-time-gate a' 'no no no yarn@4 add a' \
    35 'yarn add a --no-time-gate' '0 no no yarn add a' 40 yarn 'no no no yarn --mode=skip-build' \
    44 'yarnpkg install' 'no no no yarnpkg install --skip-builds' 36 'use yarn@1' 'no true no use yarn@1' \
    10 'npm i a' 'no no true npm i a --ignore-scripts' 10 'npm@11.19.0 ci' 'no no true npm@11.19.0 ci --ignore-scripts' \
    10 'pnpm i' 'no no no pnpm i --ignore-scripts --ignore-pnpmfile' 32 'use npm@11' 'no no true use npm@11' \
    32 up 'no no true up' 36 up 'no true true up' 32 'npx a' 'no no no npx a' 32 enable 'no no no enable'; do
    person "corepack $line; print -r -- \$? \${YARN_IGNORE_SCRIPTS-nada} \${npm_config_prefer_online-nada}" ANSWER=$code EXIT=3
    is "$code $line|$ERR|$OUT" "$code $line||$wanted"$'\n3 nada nada'
  done
  for line in 'yarn add a' 'yarn@4' 'npm i' 'npx a' 'pnpm@9 i' 'use yarn' 'use npm' up; do
    for code in 0 1 2 31 130 142; do
      person "corepack $line" ANSWER=$code
      is "$code $line|$CODE|$OUT" "$code $line|1|"
    done
  done
  person 'corepack pnpm i' ANSWER=33  # eso es solo de yarn
  is "$CODE|$OUT" '1|'
  person 'corepack yarn add a; NPM_GUARD=off corepack foo@https://h.example/x.js' ANSWER=1
  is "$OUT" 'no no no foo@https://h.example/x.js'
  for option in ksh_arrays sh_word_split no_unset err_return err_exit posix_builtins posix_identifiers no_global_export \
    warn_create_global warn_nested_var all_export typeset_silent sh_glob glob_subst null_glob no_function_argzero; do
    person "setopt $option; LOAD; corepack yarn@4 add 'a b' '' '*' --no-time-gate; print -r -- \${COREPACK_ENV_FILE-nada}" \
      ANSWER=43
    is "$option|$CODE|$ERR|$OUT" "$option|0||0 no no yarn@4 add a b  * --mode=skip-build"$'\nnada'
    is "$option|$(checked)" "$option|yarn --words --by=corepack@4 -- add a b  * --no-time-gate"
  done
}

# Lo que la revisión vio lo recibe yarn_after.py cuando yarn termina bien, y no antes
test_comes_back_after_yarn() {
  install_guard
  local seen='[["a b"], "*", "$x"]' line wanted program
  for program in yarn yarnpkg corepack; do
    script $program 'echo "corre ${0##*/}${*:+ $*}" >> "$LOG"; exit "${EXIT:-0}"'
  done
  for line wanted in \
    'yarn add a' 'yarn --words -- add a' yarn 'yarn --words --' 'yarnpkg install' 'yarn --words -- install' \
    'yarn --cwd web add a' $'yarn_own.py yarn --cwd web add a\nyarn --words -- --cwd web add a' \
    'corepack yarn@4 add a' 'yarn --words --by=corepack@4 -- add a' \
    'corepack use yarn@4' 'yarn --words --by=corepack@4 -- install --' \
    'corepack up' 'corepack --project --as-is --'; do
    person "$line; print -r -- \$? \${_npm_guard_seen-nada}" SEEN=$seen OWN=3
    is "$line|$ERR|$OUT|$(checked)" "$line||0 nada|$wanted"$'\n'"corre $line"$'\n'"yarn_after.py $seen"
    person "$line; print -r -- \$?" SEEN=$seen OWN=3 EXIT=3  # yarn falló: no se guarda nada
    is "$line|$ERR|$OUT|$(checked)" "$line||3|$wanted"$'\n'"corre $line"
    person "$line" SEEN= OWN=3  # no hay nada que guardar
    is "$line|$ERR|$OUT|$(checked)" "$line|||$wanted"$'\n'"corre $line"
    person "$line" SEEN=$seen NPM_GUARD=off
    is "$line|$ERR|$OUT|$(checked)" "$line|||corre $line"
    person "$line" SEEN=$seen OWN=3 ANSWER=1
    is "$line|$CODE|$OUT|$(checked)" "$line|1||$wanted"
  done
  script yarn 'echo "corre yarn${_npm_guard_seen+ con $_npm_guard_seen}" >> "$LOG"'
  person 'setopt all_export; LOAD; yarn add a' SEEN=$seen  # lo que corre con yarn no lo recibe
  is "$ERR|$(checked)" "|yarn --words -- add a"$'\ncorre yarn\n'"yarn_after.py $seen"
  script yarn 'echo "corre yarn $*" >> "$LOG"'
  person 'yarn add a; yarn dev; yarn dlx a' SEEN=$seen ANSWER=40
  is "$(checked)" "yarn --words -- add a
corre yarn add a --mode=skip-build
yarn_after.py $seen
corre yarn dev
yarn --words -- dlx a
corre yarn dlx a --mode=skip-build
yarn_after.py $seen"
  copied 'yarn add a' SEEN=$seen
  clean
  [[ $(checked) == *$'\n'"yarn_after.py $seen" ]]
  # Con las variables de la persona, como la revisión: las que se le ponen a la orden cambiarían lo que se ve
  person 'yarn add a --no-time-gate; export YARN_IGNORE_SCRIPTS=mía; yarn add a --no-time-gate' SEEN=$seen ANSWER=39 \
    AFTER='echo "${YARN_NPM_MINIMAL_AGE_GATE-no} ${YARN_IGNORE_SCRIPTS-no}" >> "$LOG"'
  is "$(checked | /usr/bin/grep -A 1 after)" "yarn_after.py $seen
no no
--
yarn_after.py $seen
no mía"
}

# La orden de la persona ya terminó: sale con su código y sin decir nada, pase lo que pase después
test_coming_back_changes_nothing_that_is_seen() {
  install_guard
  local after option
  for after in 'echo x; echo y >&2; exit 1' 'exit 127' 'exit 142' 'kill -ALRM $$' \
    'kill -INT $$; echo sigue >> "$LOG"; exit 1'; do
    person 'yarn add a; print -r -- $?; corepack yarn add a' SEEN=visto AFTER=$after
    is "$after|$CODE|$ERR|$OUT" "$after|0||"$'<add><a>\n0\n<yarn><add><a>'
  done
  [[ $(checked) == *$'yarn_after.py visto\nsigue' ]]  # Ctrl-C no la corta: la Terminal saldría con otro código
  for option in ksh_arrays sh_word_split no_unset err_return err_exit posix_builtins posix_identifiers no_global_export \
    warn_create_global warn_nested_var all_export typeset_silent sh_glob glob_subst null_glob no_function_argzero \
    ignore_close_braces pipe_fail no_multios no_clobber; do
    person "setopt $option; LOAD; yarn add 'a b'; print -r -- \$? \${_npm_guard_seen-nada}" SEEN='[1, "*"]' AFTER='exit 1'
    is "$option|$CODE|$ERR|$OUT|$(checked)" \
      "$option|0||<add><a b>"$'\n0 nada|yarn --words -- add a b\nyarn_after.py [1, "*"]'
  done
}

# --- El filtro de yarn 1 ---

YARNPKG=https://registry.yarnpkg.com LOCAL=http://127.0.0.1:4873
BEHIND="--registry $LOCAL --non-interactive"

# filtered CÓDIGO [VARIABLE=VALOR…]: como person, si la revisión dice que yarn 1 tiene que correr detrás del filtro.
filtered() {
  mkdir -p "$T/tmp"
  person "$1" ANSWER=96 SEEN=$'filter\t7\t'"$YARNPKG"$'\t\t' TMPDIR="$T/tmp/" "${@[2,-1]}"
  local -i tries
  while (( tries++ < 100 )) && [[ -n $(print -r -- "$T/tmp"/*(ND)) ]]; do sleep 0.05; done  # la borra otro proceso
  is "$(print -r -- "$T/tmp"/*(ND))" ''  # nunca queda la carpeta del informe
}

# install_noted_yarn: con un yarn y un corepack que anotan su orden y muestran las variables del filtro.
install_noted_yarn() {
  install_guard
  local program
  for program in yarn yarnpkg corepack; do
    script $program 'echo "corre ${0##*/} $*" >> "$LOG"; echo "${YARN_REGISTRY-no} ${npm_config_registry-no} ${NO_PROXY-no}"
exit "${EXIT:-0}"'
  done
}

test_yarn_1_runs_behind_the_filter() {
  install_noted_yarn
  local line review wanted after='print -r -- $? ${YARN_REGISTRY-no} ${npm_config_registry-no} ${NO_PROXY-no}'
  local opens="filtra 7 $YARNPKG    "
  for line review wanted in \
    'yarn add a' 'yarn --words -- add a' "yarn $BEHIND add a" yarn 'yarn --words --' "yarn $BEHIND" \
    'yarnpkg install --offline' 'yarn --words -- install --offline' "yarnpkg $BEHIND install --offline" \
    'corepack yarn@1 add a' 'yarn --words --by=corepack@1 -- add a' "corepack yarn@1 $BEHIND add a" \
    'corepack use yarn@1' 'yarn --words --by=corepack@1 -- install --' 'corepack use yarn@1' \
    'corepack up' 'corepack --project --as-is --' 'corepack up'; do
    filtered "$line; $after"
    is "$line|$ERR|$OUT" "$line||$LOCAL $LOCAL 127.0.0.1"$'\n0 no no no'
    is "$line|$(checked)" "$line|$review"$'\n'"$opens"$'\n'"corre $wanted"$'\ncierra'
  done
  filtered "yarn add a; $after" EXIT=3
  is "$ERR|$OUT" "informe|$LOCAL $LOCAL 127.0.0.1"$'\n3 no no no'
  is "$(checked)" "yarn --words -- add a"$'\n'"$opens"$'\n'"corre yarn $BEHIND add a"$'\nexplica\ncierra'
  filtered 'yarn add a' EXIT=130  # Ctrl-C no se explica
  is "$CODE|$ERR" '130|'
  script yarn 'echo "${YARN_IGNORE_SCRIPTS-no} ${YARN_REGISTRY-no}"'
  filtered 'yarn add a' ANSWER=100  # sin el código del proyecto
  is "$ERR|$OUT" "|true $LOCAL"
  for line in 32 1; do
    filtered 'yarn add a' ANSWER=$line  # si la revisión no lo pide, no se abre
    [[ $(checked) != *filtra* && $OUT != *127* ]]
  done
  for line in 96 100; do
    filtered 'yarn add a' ANSWER=$line SEEN='["lo visto"]'  # y si no dice cómo, no se corre nada
    is "$line|$CODE|$OUT" "$line|1|"
    [[ $ERR == 'npm-guard: la revisión no llegó a decir'* ]]
  done
  filtered 'yarn add a' NPM_GUARD=off
  is "$ERR|$OUT|$(checked)" '|no no|'
}

# Lo que se vio del proyecto es para yarn_after.py, que corre sin las variables del filtro.
test_comes_back_behind_the_filter() {
  install_noted_yarn
  filtered 'yarn add a' SEEN=$'[["a"], "$x"]\nfilter\t7\t'"$YARNPKG"$'\t\t' AFTER='echo "${YARN_REGISTRY-no}" >> "$LOG"'
  is "$ERR|$(checked | tail -3)" $'|yarn_after.py [["a"], "$x"]\nno\ncierra'
}

# --- Los scripts que yarn 1 no corre ---

SCRIPTS_LINE=$'scripts\t--folder\t"/a b"\t--order\tadd\t--linked\t\t--by\t\t--preinstall'

# held CÓDIGO [VARIABLE=VALOR…]: como person, si la revisión dice que los scripts los corre npm-guard.
held() { person "$1" ANSWER=36 SEEN='["lo visto"]'$'\n'"$SCRIPTS_LINE" "${@[2,-1]}"; }

# Lo que falla detiene lo que sigue, y la orden sale con su código. Mirar lo que cambió va antes que esos scripts: lo que ellos
# cambien no es de yarn.
test_scripts_of_yarn_1() {
  install_noted_yarn
  local told='--folder "/a b" --order add --linked  --by  --preinstall' review='yarn --words -- add a' line
  local before="yarn_scripts.py before $told" after="yarn_scripts.py after $told" back='yarn_after.py ["lo visto"]'
  held 'yarn add a; print -r -- $? ${_npm_guard_scripts-nada} ${_npm_guard_step-nada}'
  is "$ERR|${OUT##*$'\n'}|$(checked)" "|0 nada nada|$review"$'\n'"$before"$'\ncorre yarn add a\n'"$back"$'\n'"$after"
  held 'yarn add a' SCRIPTS='exit 7'
  is "$CODE|$ERR|$OUT|$(checked)" "7|||$review"$'\n'"$before"
  held 'yarn add a' EXIT=3
  is "$CODE|$ERR|$(checked)" "3||$review"$'\n'"$before"$'\ncorre yarn add a'
  held 'yarn add a' SCRIPTS='[ "$1" = before ] || exit 5'
  is "$CODE|$ERR|$(checked | tail -2)" "5||$back"$'\n'"$after"
  held 'yarn add a' SEEN=${SCRIPTS_LINE%$'\t'*}  # sin un preinstall ni nada que mirar
  is "$CODE|$ERR|$(checked)" "0||$review"$'\ncorre yarn add a\n'"${after% *}"
  held 'yarn add a' SEEN=  # [c]: ninguno
  is "$CODE|$ERR|$(checked)" "0||$review"$'\ncorre yarn add a'
  held 'yarn add a' ANSWER=1
  is "$CODE|$(checked)" "1|$review"
  held 'yarn add a' NPM_GUARD=off  # yarn corre los suyos
  is "$CODE|$ERR|$(checked)" '0||corre yarn add a'
  for line in 'corepack yarn@1 add a' 'corepack use yarn@1'; do
    held "$line"
    is "$CODE|$ERR|$(checked | sed 1d)" "0||$before"$'\n'"corre $line"$'\n'"$back"$'\n'"$after"
  done
}

# Un yarn o un npm que corran esos scripts también esperan, y usan la Terminal, como si los corriera yarn
test_scripts_of_yarn_1_behind_the_filter() {
  install_noted_yarn
  local seen="$SCRIPTS_LINE"$'\nfilter\t7\t'"$YARNPKG"$'\t\t'
  local note='echo "${YARN_REGISTRY-no} ${YARN_IGNORE_SCRIPTS-no} ${COREPACK_ENV_FILE-no}" >> "$LOG"'
  filtered 'yarn add a' ANSWER=100 SEEN=$seen SCRIPTS=$note
  is "$CODE|$ERR|$(checked | sed 1,2d | cut -d ' ' -f 1-3)" "0||yarn_scripts.py before --folder
$LOCAL true 0
corre yarn --registry
yarn_scripts.py after --folder
$LOCAL true 0
cierra"
  filtered 'yarn add a' ANSWER=100 SEEN=$seen SCRIPTS='exit 7'  # no falló yarn: el filtro no tiene qué explicar
  is "$CODE|$ERR|$(checked | tail -1)" '7||cierra'
  [[ $(checked) != *corre* ]]
  filtered 'yarn add a' ANSWER=100 SEEN=$seen SCRIPTS='[ "$1" = before ] || exit 5'
  is "$CODE|$ERR|$(checked | tail -1)" '5||cierra'
  filtered 'yarn add a' ANSWER=100 SEEN=$seen EXIT=3
  is "$CODE|$ERR|$(checked | tail -2)" $'3|informe|explica\ncierra'
  filtered 'yarn add a' ANSWER=100 SEEN=$seen FILTER='exit 3'  # sin el filtro no corre nada
  is "$CODE|$OUT" '1|'
  [[ $(checked) != *(corre|before)* ]]
  held 'print hola | yarn add a' SCRIPTS='[ "$1" = before ] || cat'
  is "$ERR|${OUT##*$'\n'}" '|hola'
}

# zsh no dice cómo terminó lo que Ctrl-Z detuvo
test_scripts_of_yarn_1_after_a_stop() {
  install_noted_yarn
  local code
  for code in 145 146 149 150; do
    held 'yarn add a' EXIT=$code
    is "$code|$CODE|$ERR" "$code|$code|"
    is "$(checked | tail -1 | cut -d ' ' -f 1-3)" 'yarn_scripts.py stopped --folder'
    held 'yarn add a' SCRIPTS="exit $code"
    is "$code|$CODE|$OUT" "$code|$code|"
    is "$ERR" 'npm-guard: el script «preinstall» se detuvo, y no se sabe cómo terminó, así que yarn no corrió. Repite la orden.'
    held 'yarn add a' SCRIPTS='[ "$1" = before ] || exit '$code
    is "$code|$CODE|$ERR" "$code|$code|"
    person 'yarn add a' EXIT=$code ANSWER=36  # sin scripts no hay nada que decir
    is "$code|$CODE|$ERR|$(checked | tail -1)" "$code|$code||corre yarn add a"
  done
  held 'yarn add a' EXIT=130
  is "$CODE|$ERR|$(checked | tail -1)" '130||corre yarn add a'
}

# `yarn create` le pasa la variable al programa que corre, y un yarn del 2.0 al 4.14 se detiene con ella
test_scripts_of_yarn_1_when_create_fails() {
  install_noted_yarn
  local seen='["lo visto"]'$'\nscripts\t--folder\t"/g"\t--order\tcreate\t--linked\t\t--by\t\t--without-project'
  held 'yarn create a' SEEN=$seen EXIT=1
  is "$CODE|$ERR" '1|npm-guard: «yarn create» terminó con un error. Corrió sin scripts de instalación, y un yarn más nuevo '\
'que el 1 se puede detener por eso. Si el proyecto nuevo usa otro yarn, repite la orden con NPM_GUARD=off delante.'
  [[ $(checked) != *yarn_scripts.py* ]]
  held 'yarn create a' SEEN=$seen EXIT=130  # lo detuvo la persona
  is "$CODE|$ERR" '130|'
  held 'yarn create a' SEEN=$seen
  is "$CODE|$ERR|$(checked | tail -1 | cut -d ' ' -f 1-2)" '0||yarn_scripts.py after'
  held 'yarn add a' EXIT=1
  is "$CODE|$ERR" '1|'
}

# yarn 1 anota si instaló sin scripts, y `yarn check` lo compara: sin la misma variable diría que falta instalar
test_check_of_yarn_1() {
  install_guard
  script yarn 'echo "$* ${YARN_IGNORE_SCRIPTS-no}"'
  person 'yarn check --integrity' OWN=5
  is "$ERR|$OUT|$(checked)" '|check --integrity true|yarn_own.py yarn check --integrity'
  person 'yarn check'
  is "$ERR|$OUT|$(checked)" '|check no|yarn_own.py yarn check'
  person 'yarn run check; NPM_GUARD=off yarn check'
  is "$ERR|$OUT|$(checked)" $'|run check no\ncheck no|'
}

test_scripts_of_yarn_1_that_cannot_run() {
  install_guard
  script yarn 'mv "$GUARD/npm-guard/yarn_scripts.py" "$HOME"'
  held 'yarn add a' GUARD="$GUARD" SEEN=${SCRIPTS_LINE%$'\t'*}
  is "$CODE|$ERR" '1|npm-guard: no se encontró Python o npm-guard.py, así que no corrió ningún script de instalación.'
}

test_scripts_of_yarn_1_with_any_option() {
  install_noted_yarn
  local option told='--folder "/a b" --order add --linked  --by  --preinstall'
  for option in ksh_arrays sh_word_split no_unset err_return err_exit posix_builtins posix_identifiers no_global_export \
    warn_create_global warn_nested_var all_export typeset_silent sh_glob glob_subst null_glob no_function_argzero \
    ignore_close_braces pipe_fail no_multios no_clobber csh_null_glob ksh_glob ksh_typeset no_bg_nice; do
    held "setopt $option; LOAD; yarn add 'a b' '' '*'; print -r -- \$? \${YARN_IGNORE_SCRIPTS-nada}; SCRIPTS='exit 4' yarn"
    is "$option|$CODE|$ERR|${OUT##*$'\n'}" "$option|4||0 nada"
    is "$option|$(checked | sed 1d)" "$option|yarn_scripts.py before $told
corre yarn add a b  *
yarn_after.py [\"lo visto\"]
yarn_scripts.py after $told
yarn --words --
yarn_scripts.py before $told"
  done
}

# El proxy va en las variables del filtro, porque ps muestra las opciones. yarn también usaría para 127.0.0.1 el de un archivo.
test_filter_with_the_proxy_and_the_certificates_of_the_person() {
  install_guard
  local proxy=http://ana:clave@proxy.example:80 seen=$'filter\t30\t'"$YARNPKG"$'\t/a b/ca.pem\t'
  script yarn 'echo "${YARN_PROXY-no} ${YARN_HTTPS_PROXY-no} ${HTTPS_PROXY-no} ${NO_PROXY-no} ${no_proxy-no}"'
  filtered 'yarn add a' SEEN="$seen$proxy" NO_PROXY=x.example
  is "$ERR|$OUT" "|false $proxy no x.example,127.0.0.1 no"
  is "$(checked | sed -n 2p)" "filtra 30 $YARNPKG --cafile /a b/ca.pem $proxy "
  filtered 'yarn add a' SEEN="${seen}false" HTTPS_PROXY=http://x.example no_proxy=y.example
  is "$ERR|$OUT" "|false false http://x.example y.example,127.0.0.1 y.example,127.0.0.1"
  is "$(checked | sed -n 2p)" "filtra 30 $YARNPKG --cafile /a b/ca.pem http://x.example *"
  filtered 'yarn add a' HTTPS_PROXY=http://x.example NO_PROXY=\*
  is "$ERR|$OUT" '|no no http://x.example * no'
  is "$(checked | sed -n 2p)" "filtra 7 $YARNPKG   http://x.example *"
}

# yarn lee cada variable con cualquier mayúscula: si hay dos, gana una cualquiera.
test_registry_of_the_person_with_other_letters() {
  install_guard
  script yarn '/usr/bin/env | /usr/bin/grep -i _registry= | LC_ALL=C sort'
  filtered 'yarn add a; print fin; /usr/bin/env | /usr/bin/grep -i _registry= | LC_ALL=C sort' \
    NPM_CONFIG_REGISTRY=$YARNPKG yarn_registry=$YARNPKG
  is "$ERR|$OUT" "|NPM_CONFIG_REGISTRY=$LOCAL
YARN_REGISTRY=$LOCAL
npm_config_registry=$LOCAL
yarn_registry=$LOCAL
fin
NPM_CONFIG_REGISTRY=$YARNPKG
yarn_registry=$YARNPKG"
}

test_filter_that_does_not_start() {
  install_noted_yarn
  local filter said
  local no='npm-guard: no se pudo abrir el filtro que esconde las versiones muy nuevas, y sin él yarn no se corre. Repite la '
  no+='orden. Si vuelve a pasar, `mcg npm-guard ayuda` dice cómo seguir.'
  sed -i '' 's/read -r -t 10 /read -r -t 1 /' "$GUARD/npm-guard/npm-guard.zsh"
  for filter said in 'exit 3' $no 'echo; cat' $no 'echo x4873; cat' $no 'echo 0; cat' $no 'echo 70000; cat' $no \
    'sleep 3' $no 'echo Traceback >&2' $no 'echo 4873; cat' $no \
    'echo "npm-guard: el proxy no sirve" >&2; echo otra >&2; exit 3' \
    $'npm-guard: el proxy no sirve\nnpm-guard: sin ese filtro no hay espera, así que yarn no se corre.'; do
    filtered 'yarn add a; print -r -- $?' FILTER=$filter
    is "$filter|$ERR|$OUT" "$filter|$said|1"
    [[ $(checked) != *corre* ]]
  done
  filtered 'yarn add a' TMPDIR="$T/no-está"
  is "$CODE|$ERR|$OUT" "1|$no|"
}

test_filter_that_dies() {  # yarn ya no encuentra dónde preguntar
  install_guard
  script yarn 'while kill -0 "$(cat "$HOME/filtro")" 2>/dev/null; do sleep 0.05; done; exit 1'
  filtered 'yarn add a' FILTER='echo $$ > "$HOME/filtro"; echo x > "$report"; echo 4873; exec >&-; sleep 0.2'
  is "$CODE|$ERR" '1|npm-guard: el filtro que esconde las versiones muy nuevas se cerró antes que yarn. Repite la orden.'
}

test_filter_with_any_option() {
  install_noted_yarn
  local option
  for option in ksh_arrays sh_word_split no_unset err_return err_exit posix_builtins posix_identifiers no_global_export \
    warn_create_global warn_nested_var all_export typeset_silent sh_glob glob_subst null_glob no_function_argzero \
    ignore_close_braces pipe_fail no_multios no_clobber csh_null_glob ksh_glob ksh_typeset no_bg_nice; do
    filtered "setopt $option; LOAD; yarn add 'a b' '' '*'; print -r -- \$? \${YARN_REGISTRY-nada}; EXIT=4 yarn"
    is "$option|$CODE|$ERR|$OUT" "$option|4|informe|$LOCAL $LOCAL 127.0.0.1"$'\n0 nada\n'"$LOCAL $LOCAL 127.0.0.1"
    is "$option|$(checked | /usr/bin/grep corre)" \
      "$option|corre yarn $BEHIND add a b  *"$'\n'"corre yarn $BEHIND"
  done
  for option in ksh_arrays sh_word_split no_unset err_return err_exit ksh_typeset all_export glob_subst; do
    filtered "setopt $option; LOAD; yarn add 'a b' '*'" SEEN=$PRIVATE_NAMES EXIT=5
    is "$option|$CODE|$ERR|$(checked | /usr/bin/grep busca)" \
      "$option|5|de @a/x|busca $YARNPKG /ca.pem @a/x @b/y http://x.example"
  done
  # Lo que corre con yarn no recibe las puntas del filtro
  script yarn '/usr/bin/env | /usr/bin/grep -cE "^_npm_guard_(pid|hold|notes|seen|filter)="; echo /dev/fd/*'
  filtered 'setopt all_export; LOAD; yarn add a; NPM_GUARD=off yarn add a'
  is "$ERR|${OUT%%$'\n/'*}|${${(f)OUT}[2]}" "|0|${${(f)OUT}[4]}"
}

test_filter_with_the_function_of_the_person() {
  install_noted_yarn
  filtered 'setopt extended_glob
yarn() { [[ b == ^a ]] && print -r -- "mía $0"; command yarn "$@"; }
LOAD; yarn add a; whence -w yarn'
  is "$ERR|$OUT" $'|mía yarn\n'"$LOCAL $LOCAL 127.0.0.1"$'\nyarn: function'
  copied 'yarn add a' ANSWER=96 SEEN=$'filter\t7\t'"$YARNPKG"$'\t\t'
  is "$CODE|$ERR|$OUT" "0||$LOCAL $LOCAL 127.0.0.1"
}

# Los paquetes que pueden ser privados: el filtro no tiene la contraseña, y para él no existen.
PRIVATE_NAMES=$'filter\t7\t'"$YARNPKG"$'\t/ca.pem\thttp://x.example\t@a/x\t@b/y'

# Los nombra filter.py, y sigue la persona. La orden corre una sola vez, y nada le quita la espera a un scope.
test_yarn_1_with_private_packages() {
  install_guard
  local line runs program
  for program in yarn corepack; do
    script $program 'echo "corre ${0##*/} $*" >> "$LOG"; /usr/bin/env | /usr/bin/grep -i "^npm_config_@"; exit "${EXIT:-1}"'
  done
  local opens="filtra 7 $YARNPKG --cafile /ca.pem http://x.example "
  for line runs in 'yarn add a' "yarn $BEHIND add a" 'corepack yarn add a' "corepack yarn $BEHIND add a"; do
    filtered "$line; print -r -- \$? \${HTTPS_PROXY-no}" SEEN=$PRIVATE_NAMES EXIT=3
    is "$ERR|$OUT" 'de @a/x|3 no'
    is "$(checked | sed 1d)" "$opens"$'\n'"corre $runs"$'\n'"busca $YARNPKG /ca.pem @a/x @b/y http://x.example"$'\ncierra'
  done
  filtered 'yarn add a' SEEN=${PRIVATE_NAMES/\/ca.pem}  # sin un archivo de certificados
  [[ $(checked) == *$'\n'"busca $YARNPKG  @a/x @b/y http://x.example"$'\n'* ]]
  filtered 'yarn add a' SEEN=$PRIVATE_NAMES EXIT=130  # Ctrl-C no se explica
  is "$CODE|$ERR" '130|'
  filtered 'yarn() { command yarn "$@"; }; LOAD; yarn add a' SEEN=$PRIVATE_NAMES
  is "$CODE|$ERR|$(checked | /usr/bin/grep -c corre)" '1|de @a/x|1'
}

test_filter_leaves_nothing() {
  install_noted_yarn
  local line count
  filtered 'zmodload zsh/parameter; LOAD; after=() before=()
before=(${(k)parameters} ${(k)builtins} ${(k)modules} $! /dev/fd/*)
yarn add a; EXIT=3 yarn
after=(${(k)parameters} ${(k)builtins} ${(k)modules} $! /dev/fd/*); print -r -- quedó ${after:|before}' \
    SEEN=$PRIVATE_NAMES
  is "$ERR|${OUT##*$'\n'}" 'de @a/x|quedó'
  filtered 'zmodload zsh/system; yarn add a; print -r -- $+builtins[sysread] $+sysparams'
  is "$ERR|${OUT##*$'\n'}" '|1 1'
  for line count in 'yarn add a | cat' 1 '(yarn add a; true)' 1 'print -r -- "$(yarn add a)"' 1 'yarn add a & wait' 1 \
    'yarn add a & yarn add b; wait' 2; do
    filtered "$line; print fin"
    is "$line|$ERR|$(checked | /usr/bin/grep -c filtra)|$(checked | /usr/bin/grep -c cierra)" "$line||$count|$count"
  done
}

test_corepack_that_is_not_there() {
  install_guard
  rm "$T/bin/corepack"
  local line
  for line in 'yarn add a' 'pnpm i' 'foo' 'use yarn'; do
    person "corepack $line"
    is "$line|$CODE|$(checked)" "$line|127|"
    [[ $ERR == *'command not found: corepack' && $ERR != *npm-guard* ]]
  done
}

test_corepack_of_the_person_is_used() {
  install_guard
  rm "$T/bin/corepack"
  person 'corepack() { print -r -- "mía $0 $* ${YARN_IGNORE_SCRIPTS-no} ${COREPACK_ENV_FILE-no}"; return 5; }
LOAD; corepack yarn add a; print $?; corepack pnpm i; corepack enable; corepack foo@x; whence -w corepack' ANSWER=36
  is "$CODE|$OUT" $'0|mía corepack yarn add a true 0\n5\nmía corepack enable no 0\ncorepack: function'
  is "$(checked)" $'yarn --words --by=corepack -- add a\npnpm --project --by=corepack --'
  BEFORE='corepack() { print -r -- "mía $*"; }' copied "corepack yarn add 'a b'"
  is "$(checked)" 'yarn --words --by=corepack -- add a b'
}

# Con un .corepack.env, el proyecto elegiría de dónde saca corepack el gestor. yarn, pnpm y npm pueden ser los de corepack
test_file_of_the_project_with_variables_of_corepack() {
  install_guard
  local program line said='npm-guard: «~/p/.corepack.env» puede cambiar qué gestor corre corepack y de dónde lo baja. '
  said+='Esta orden no lo lee.'
  mkdir -p "$T/home/p/a" "$T/corepack/dist"
  for program in npm npx pnpm pnpx pn pnx bun bunx yarn yarnpkg corepack; do
    script $program 'echo "${0##*/} ${COREPACK_ENV_FILE-no}"'
  done
  for program in yarn yarnpkg pnpm pnpx pn pnx npm npx; do
    person "cd ~/p; $program dev; $program add a; print \${COREPACK_ENV_FILE-no}"
    is "$program|$ERR|$OUT" "$program||$program 0"$'\n'"$program 0"$'\nno'
  done
  for program in bun bunx; do
    person "cd ~/p; $program i a"
    is "$ERR|$OUT" "|$program no"
  done
  print 'COREPACK_HOME=./x' > "$T/home/p/.corepack.env"
  # Estos no son los de corepack: no lo leen
  for line in 'yarn dev' 'yarn add a' 'pnpm i' 'npx a' 'npm i' 'npm run dev' 'pnpm dev'; do
    person "cd ~/p/a; $line"
    is "$line|$ERR|$OUT" "$line||${line%% *} 0"
  done
  is "$(checked)" ''
  for program in yarn yarnpkg pnpm pnpx npm npx; do
    mv "$T/bin/$program" "$T/corepack/dist/$program.js"
    ln -s "$T/corepack/dist/$program.js" "$T/bin/$program"
  done
  for line in 'yarn dev' 'yarn add a' 'yarnpkg dev' 'pnpm i' 'pnpm dev' 'pnpx a' 'npm i' 'npm run dev' 'npx a' \
    'corepack yarn dev' 'corepack pnpm@9 i' 'corepack enable'; do
    person "cd ~/p/a; $line; print \${COREPACK_ENV_FILE-no}"
    program=${line%% *}
    is "$line|$ERR|$OUT" "$line|$said|$program 0"$'\nno'
  done
  person 'cd ~/p/a; yarn dev'  # con ese archivo Python ya no tiene nada que mirar
  is "$(checked)" ''
  person 'cd ~/p; yarn dev; pnpm add a; npm i; corepack pnpm i' ANSWER=1
  is "$OUT|$ERR" "yarn 0|$said"
  person 'cd ~/p; yarn dev; print $COREPACK_ENV_FILE' COREPACK_ENV_FILE=0
  is "$ERR|$OUT" $'|yarn 0\n0'
  person 'cd ~/p; yarn add a; pnpm i; npm i; corepack yarn' NPM_GUARD=off
  is "$ERR|$OUT" $'|yarn no\npnpm no\nnpm no\ncorepack no'
  mv "$T/home/p/.corepack.env" "$T/home/p/otro.env"
  person 'cd ~/p; yarn dev; print $COREPACK_ENV_FILE' COREPACK_ENV_FILE=otro.env
  is "$ERR|$OUT" "${said/.corepack.env/otro.env}"$'|yarn 0\notro.env'
  person 'cd ~/p; yarn dev' COREPACK_ENV_FILE="$T/home/p/otro.env"
  is "$ERR" "${said/.corepack.env/otro.env}"
  mv "$T/home/p/otro.env" "$T/otro.env"
  person 'cd ~/p; yarn dev' COREPACK_ENV_FILE=../../otro.env
  is "$ERR" "${said/\~\/p\/.corepack.env/${T:A}/otro.env}"
  mkdir "$T/home/p/"$'a\nb'
  print x > "$T/home/p/"$'a\nb/.corepack.env'
  person $'cd ~/p/a*b; yarn dev'
  is "$ERR" "${said/p\//p/a\\nb/}"
  # A la revisión tampoco le cuenta, con cualquier orden
  script python 'echo "${COREPACK_ENV_FILE-no}" >> "$LOG"; exit 32'
  person 'mcg npm-guard confiar yarn; mcg npm-guard proyectos; pnpm i; yarn add a; print ${COREPACK_ENV_FILE-no}'
  is "$OUT|$(checked)" $'pnpm 0\nyarn 0\nno|0\n0\n0\n0'
}

# yarn 2 no conoce una opción que la protección deja en ~/.yarnrc.yml, y se detiene: solo entonces se dice cómo seguir
test_hint_after_yarn_2_stops() {
  install_guard
  local hint='npm-guard: yarn 2 se detiene si encuentra una opción que no conoce, como «npmMinimalAgeGate» en ~/.yarnrc.yml. '
  hint+='Si es por eso, hay dos salidas: subir el proyecto a yarn 3 o más nuevo, o quitar esa línea y marcar el '
  hint+='aviso como revisado.'
  person 'yarn install' ANSWER=48 EXIT=1
  is "$CODE|$ERR" "1|$hint"
  person 'yarn install' ANSWER=48
  clean
  person 'yarn install' ANSWER=32 EXIT=1
  is "$CODE|$ERR" '1|'
  person 'corepack yarn@2 install' ANSWER=48 EXIT=1
  is "$CODE|$ERR" "1|$hint"
  person 'yarn --cwd web dev' OWN=4 EXIT=1
  is "$CODE|$ERR|$(checked)" "1|$hint|yarn_own.py yarn --cwd web dev"
}

# Con las órdenes que no instalan nada, Python solo corre si un archivo puede elegir otro yarn
test_yarn_dev_starts_python_only_if_it_has_to() {
  install_guard
  local file text name
  mkdir -p "$T/a/b"
  person "cd ${(qq)T}/a/b; yarn dev" OWN=3 ANSWER=1
  clean
  is "$OUT|$(checked)" '<dev>|'
  for file in .yarnrc .yarnrc.yml a/.yarnrc a/b/.yarnrc.yml; do
    print x > "$T/$file"
    person "cd ${(qq)T}/a/b; yarn dev x"
    clean
    is "$file|$OUT|$(checked)" "$file|<dev><x>|yarn_own.py yarn dev x"
    person "cd ${(qq)T}/a/b; corepack yarn@4 dev x"
    is "$file|$OUT|$(checked)" "$file|<yarn@4><dev><x>|yarn_own.py corepack@4 dev x"
    rm "$T/$file"
  done
  # Los de la carpeta personal son de la persona
  print x > "$T/home/.yarnrc"; print x > "$T/home/.yarnrc.yml"; mkdir "$T/home/p"
  person "cd ${(qq)T}/home/p; yarn dev"
  is "$OUT|$(checked)" '<dev>|'
  print x > "$T/a/otro.yml"
  person "cd ${(qq)T}/a/b; yarn dev" YARN_RC_FILENAME=otro.yml
  is "$(checked)" 'yarn_own.py yarn dev'
  rm "$T/a/otro.yml"
  # Estas dos eligen el yarn, o le agregan código, sin ningún archivo. Para yarn 2 o más nuevo, con cualquier mayúscula
  for name in YARN_YARN_PATH YARN_PLUGINS yarn_yarn_path Yarn_Plugins; do
    person "cd ${(qq)T}/a/b; yarn dev" $name=./x.cjs
    is "$name|$OUT|$(checked)" "$name|<dev>|yarn_own.py yarn dev"
  done
  # packageManager puede ser una dirección. La versión 2 también cuenta, para explicar su error
  for text name in '{}' '' '{"packageManager": "yarn@4.12.0"}' '' '{"packageManager":"yarn@1.22.22+sha512.aB0/+="}' '' \
    '{"packageManager": "pnpm@9.0.0"}' '' '{"packageManager": "yarn@https://a.example/x.js"}' yes \
    '{"packageManager": "yarn@4.1.0", "packageManager": "yarn@https://a.example/x.js"}' yes \
    '{"package\u004danager": "yarn@https://a.example/x.js"}' yes '{"devEngines": {"packageManager": {}}}' yes \
    '{"packageManager": "yarn@2.4.3"}' yes '{"packageManager": "yarn@20.0.0"}' '' '{"packageManager": 3}' yes; do
    print -r -- "$text" > "$T/a/package.json"
    person "cd ${(qq)T}/a/b; yarn dev"
    clean
    is "$text|$OUT|$(checked)" "$text|<dev>|${name:+yarn_own.py yarn dev}"
  done
  # Lo que no se puede leer, o es enorme, lo mira Python, que tiene su límite
  rm "$T/a/package.json"
  mkfifo "$T/a/package.json"
  person "cd ${(qq)T}/a/b; yarn dev"
  is "$OUT|$(checked)" '<dev>|yarn_own.py yarn dev'
  rm "$T/a/package.json"
  /usr/bin/python3 -I -c 'print("{" + " " * 2_000_000 + "}")' > "$T/a/package.json"
  person "cd ${(qq)T}/a/b; yarn dev"
  is "$OUT|$(checked)" '<dev>|yarn_own.py yarn dev'
  print '{}' > "$T/a/package.json"
  person "sysread() { return 2 }; cd ${(qq)T}/a/b; yarn dev"  # un disco que falla
  is "$OUT|$(checked)" '<dev>|yarn_own.py yarn dev'
  rm "$T/a/package.json"
  mkfifo "$T/a/.yarnrc"
  person "cd ${(qq)T}/a/b; yarn dev"
  is "$OUT|$(checked)" '<dev>|yarn_own.py yarn dev'
}

test_yarn_that_is_in_the_project() {
  install_guard
  mkdir -p "$T/a/node_modules/.bin" "$T/a/b"
  cp "$T/bin/yarn" "$T/a/node_modules/.bin"
  print '{}' > "$T/a/package.json"
  person "path=(node_modules/.bin \$path); cd ${(qq)T}/a; yarn dev"
  is "$OUT|$(checked)" '<dev>|yarn_own.py yarn dev'
  person "path=(${(qq)T}/a/node_modules/.bin \$path); cd ${(qq)T}/a/b; yarn dev"
  is "$OUT|$(checked)" '<dev>|yarn_own.py yarn dev'
  mv "$T/a/node_modules/.bin/yarn" "$T/a/node_modules/.bin/corepack"
  person "path=(node_modules/.bin \$path); cd ${(qq)T}/a; yarn dev"
  is "$(checked)" ''
  person "path=(node_modules/.bin \$path); cd ${(qq)T}/a; corepack yarn dev"
  is "$(checked)" 'yarn_own.py corepack dev'
  mv "$T/a/node_modules/.bin/corepack" "$T/a/node_modules/.bin/yarn"
  person "path=(${(qq)T}/a/node_modules/.bin \$path); cd ${(qq)T}/home; yarn dev"
  is "$OUT|$(checked)" '<dev>|'
}

test_yarn_dev_that_has_to_be_reviewed() {
  install_guard
  mkdir "$T/a"
  print x > "$T/a/.yarnrc"
  person "cd ${(qq)T}/a; yarn dev --x" OWN=3 ANSWER=1
  is "$CODE|$OUT|$(ran)|$(checked)" $'1|||yarn_own.py yarn dev --x\nyarn --words -- dev --x'
  person "cd ${(qq)T}/a; yarn dev --x" OWN=3 ANSWER=32 EXIT=7
  is "$CODE|$ERR|$OUT" '7||<dev><--x>'
  local code
  for code in 1 2 6 139 142; do  # si no terminó de mirar, la revisión entera dice qué pasó
    person "cd ${(qq)T}/a; yarn dev" OWN=$code ANSWER=1
    is "$code|$CODE|$ERR|$(checked | tail -1)" "$code|1||yarn --words -- dev"
  done
  person "cd ${(qq)T}/a; yarn dev" OWN=3 ANSWER=1 NPM_GUARD=off
  is "$OUT|$ERR|$(checked)" '<dev>||'
}

test_yarn_that_is_not_there() {
  install_guard
  rm "$T/bin/"{yarn,yarnpkg}
  person 'yarn add a'
  is "$CODE|$(checked)" '127|'
  [[ $ERR == *'command not found: yarn' && $ERR != *npm-guard* ]]
}

test_project_that_takes_too_long() {
  install_guard
  person 'npm install' ANSWER=142
  is "$CODE|$OUT|$(ran)" '1||'
  [[ $ERR == 'npm-guard: '*'demasiado'*' No se instaló nada.' && $ERR != *NPM_GUARD* ]]
  person 'yarn --cwd web dev' OWN=142 ANSWER=142
  is "$CODE|$OUT|$(ran)" '1||'
  [[ $ERR == 'npm-guard: '*'demasiado'*' No se corrió nada.' ]]
}

test_guard_off() {
  install_guard
  person 'npm i a' NPM_GUARD=off
  clean
  is "$(checked)" ''
  is "$OUT" '<i><a>'
  person 'NPM_GUARD=off npm i a; npm i b'
  is "$(checked)" 'npm --project --named -- b'
}

# --- El programa de verdad ---

test_real_program_gets_everything_as_it_came() {
  install_guard
  local program
  for program in npm npx pnpm pnpx pn pnx bun bunx yarn yarnpkg; do
    person "$program run '' 'a b' \$'c\\nd' '*' -n '\$x'"
    clean
    is "$OUT" $'<run><><a b><c\nd><*><-n><$x>'
    person "$program i a" EXIT=37
    is "$CODE$ERR" 37
  done
  script npm 'cat; echo aviso >&2; exit 3'
  person 'print -rn -- "entrada" | npm i a > '"$T/npm-out"
  is "$CODE|$OUT|$ERR|$(<"$T/npm-out")" '3||aviso|entrada'
}

# Con la huella de otro paquete en la lista, npm sacaría ese de su caché, sin mirar el nombre. Así pregunta por la dirección.
test_npm_does_not_trust_its_cache() {
  install_guard
  local program line option
  for program in npm npx pnpm pnpx pn pnx bun bunx yarn yarnpkg; do
    script $program 'echo "${0##*/} ${npm_config_prefer_online-no} $*"; exit "${EXIT:-0}"'
  done
  for program in npm npx pnpm pnpx pn pnx bun bunx yarn yarnpkg; do
    line=no
    [[ $program != npm ]] || line=true
    person "$program i a -- b; print -r -- \$? \${npm_config_prefer_online-nada}" EXIT=3
    is "$OUT" "$program $line i a -- b"$'\n3 nada'
    copied "$program i a; print -r -- \${npm_config_prefer_online-nada}"
    is "$OUT" "$program $line i a"$'\nnada'
  done
  person 'npm ci; npm update; /usr/bin/env | /usr/bin/grep -c prefer_online' ANSWER=10
  is "$OUT" $'npm true ci --ignore-scripts\nnpm true update\n0'
  person 'NPM_GUARD=off npm i; export NPM_GUARD=off; npm i; unset NPM_GUARD; npm i'
  is "$OUT" $'npm no i\nnpm no i\nnpm true i'
  # Lo que haya puesto la persona queda como estaba
  person 'export npm_config_prefer_online=false; npm i; /usr/bin/env | /usr/bin/grep prefer_online'
  is "$OUT" $'npm true i\nnpm_config_prefer_online=false'
  person 'npm_config_prefer_online=mía; npm i; print -r -- $npm_config_prefer_online; /usr/bin/env | /usr/bin/grep -c prefer_online'
  is "$OUT" $'npm true i\nmía\n0'
  for option in ksh_arrays sh_word_split no_unset err_return err_exit posix_builtins posix_identifiers no_global_export \
    warn_create_global warn_nested_var all_export typeset_silent sh_glob; do
    person "setopt $option; LOAD; npm i 'a b'; print -r -- \${npm_config_prefer_online-nada}"
    is "$option|$CODE|$ERR|$OUT" "$option|0||npm true i a b"$'\nnada'
  done
}

test_npm_does_not_trust_its_cache_when_it_is_a_function() {
  local lazy first
  for lazy in $LAZY_PLUGIN $LAZY_SNIPPET; do
    lazy_nvm
    script npm 'exit 1'
    print -r -- $'#!/bin/sh\necho "npm ${npm_config_prefer_online-no} $*"' > "$T/nvm/npm"
    for first in npm nvm; do
      person "$lazy LOAD; $first i a; npm i b; print -r -- \${npm_config_prefer_online-nada}"
      clean
      [[ $OUT == *$'npm true i b\nnada' && ( $first == nvm || $OUT == $'npm true i a\n'* ) ]] || is "$OUT" 'npm true'
      BEFORE=$lazy copied "$first i a; npm i b; print -r -- \${npm_config_prefer_online-nada}"
      [[ $OUT == *$'npm true i b\nnada' ]] || is "$OUT" 'npm true'
    done
  done
}

test_cancelled() {
  install_guard
  local program answer
  for program in 'npm i' npx 'pnpm add' pnpx 'pn add' pnx 'bun add' bunx 'yarn add' 'yarnpkg dlx'; do
    person "$program a" ANSWER=1
    is "$CODE|$OUT|$(ran)" '1||'
  done
  for answer in 2 9 13 31 {33..64} 96 100 130 139; do  # Python no terminó la revisión, o ese código es solo de yarn
    for program in 'npm i' 'pnpm add' 'bun add'; do
      person "$program a" ANSWER=$answer
      is "$answer|$program|$CODE|$(ran)" "$answer|$program|1|"
    done
  done
}

# Con 0 sale también un programa vacío, o a medias: seguir es solo 32
test_goes_on_only_with_32() {
  install_guard
  local program file
  local said='npm-guard: la revisión no llegó a decir si se puede seguir, así que no se corrió nada. Vuelve a instalar '
  said+='mac-code-guard.'
  for program in 'npm i' npx 'pnpm add' pnpx 'pn add' pnx 'bun add' bunx 'yarn add' 'yarnpkg dlx'; do
    for file in person copied; do
      $file "$program a" ANSWER=0
      is "$file|$program|$CODE|$ERR|$(ran)" "$file|$program|1|$said|"
      $file "$program a" ANSWER=32
      clean
      [[ -n $(ran) ]]
    done
  done
  person 'yarn --cwd a dev' OWN=0 ANSWER=1
  is "$CODE|$ERR|$(checked)" $'1||yarn_own.py yarn --cwd a dev\nyarn --words -- --cwd a dev'
  print -r -- /usr/bin/python3 > "$GUARD/etc/python"
  for file in yarn_own npm-guard; do
    : > "$GUARD/npm-guard/$file.py"
  done
  for program in 'npm i a' 'npx a' 'pnpm add a' 'bun add a' 'yarn add a' 'yarn --cwd a add a' 'yarn --cwd a dev'; do
    person "$program"
    is "$program|$CODE|$ERR|$(ran)" "$program|1|$said|"
  done
}

# Solo lo pide al revisar una orden: en las demás, 0 es que todo está bien. La función de la 1.1.0, que sigue en las Terminales
# que ya estaban abiertas, no lo pide, y con 32 cancelaría.
test_asks_for_32_with_an_argument() {
  install_guard
  script python 'shift 3; echo "$*" >> "$LOG"; exit 32'
  person 'npm i a; npx a; pnpm add a; bun install'
  clean
  is "$(checked)" 'npm --project --named --go-on-32 -- a
npx --exec --go-on-32 -- a
pnpm --project --named --go-on-32 -- a
bun --project --go-on-32 --'
  person 'mcg npm-guard revisar a; mcg npm-guard confiar; mcg npm-guard proyectos; mcg npm-guard olvidar; mcg npm-guard estado; yarn add a'
  [[ $(checked) == $'npm --report -- a\nauto --project --trust\nnpm --projects\nnpm --forget\n'* ]]
  [[ $(checked) != *--go-on-32* ]]
}

# Las dos piezas de verdad, en un proyecto de confianza que no trae nada: es lo que se dañaría si una no entiende a la otra
test_the_real_review_goes_on() {
  install_guard
  local line trust='import runpy, sys; runpy.run_path(sys.argv[1])["open_trusted"]().add(sys.argv[2], [])'
  print -r -- /usr/bin/python3 > "$GUARD/etc/python"
  mkdir -p "$T/home/web" "$T/home/Library/Application Support"
  print '{}' > "$T/home/web/package.json"
  HOME="$T/home" /usr/bin/python3 -I -B -c "$trust" "$GUARD/npm-guard/npm-guard.py" "${T:A}/home/web"
  for line in 'npm install' 'pnpm install' 'bun install'; do
    person "cd ~/web; $line"
    is "$line|$CODE|$ERR|$OUT" "$line|0|  ✓ no pide paquetes|<install>"
  done
  print '{"scripts": {"postinstall": "node x.js"}}' > "$T/home/web/package.json"
  for line in 'npm install' 'pnpm install' 'bun install'; do
    person "cd ~/web; $line"
    is "$line|$CODE|$OUT" "$line|1|"
    [[ $ERR == *'npm-guard: instalación cancelada.' ]]
  done
}

test_python_is_isolated_and_does_not_eat_the_input() {
  install_guard
  script python 'echo "$1 $2 $3" >> "$LOG"; cat >> "$LOG"; exit 32'
  person 'print entrada | npm i a'
  clean
  is "$(checked)" "-I -B $GUARD/npm-guard/npm-guard.py"
}

test_says_when_it_cannot_check() {
  install_guard
  local broken=$T/bin/broken
  script broken 'exit 127'
  print -r -- "$broken" > "$GUARD/etc/python"
  person 'npm i a'
  is "$CODE|$OUT" '0|<i><a>'
  [[ $ERR == 'npm-guard: '*'sin revisar'* && $ERR != *$'\n'* ]]
  person 'cd "$HOME"; print {} > package.json; npm install'
  is "$CODE|$OUT" '0|<install>'
  [[ $ERR == *'así que la orden continúa, sin revisar los paquetes ni el código del proyecto.' ]]
  person 'npm run a; npm install -g'
  is "$ERR" ''

  print -r -- "$T/bin/python" > "$GUARD/etc/python"
  local file
  for file in npm-guard/{npm-guard,yarn{,_run,_order,_plan,_own,_brings,_after},filter}.py \
    npm-guard/yarn_{scripts,installed,published,project}.py \
    npm-guard/{in_force,workspaces,project,lockfiles,asked,answers,names,specs,options,yaml_text}.py \
    npm-guard/{script_words,seals,trusted}.py \
    lib/{config_readers,store,download,advice,tasks,wait_days,own_list}.py; do
    mv "$GUARD/$file" "$T/away"
    person 'npm i a'
    is "$file|$CODE|$OUT|$(checked)" "$file|0|<i><a>|"
    [[ $ERR == 'npm-guard: '*'sin revisar'* && $ERR != *$'\n'* ]]
    mv "$T/away" "$GUARD/$file"
  done
}

test_apple_python_is_not_called_without_its_tools() {  # abriría una ventana para instalarlas
  install_guard
  rm "$GUARD/etc/python"
  person 'function /usr/bin/xcode-select { return 2; }; function /usr/bin/python3 { print ventana; }; LOAD; npm i a'
  is "$CODE|$OUT" '0|<i><a>'
  [[ $ERR == *'sin revisar'* ]]
}

test_python_path_is_only_data() {
  install_guard
  # El de Apple corre este programa, que anota sus argumentos como el Python simulado
  print -r -- 'import os, sys; print(" ".join(["apple"] + sys.argv[1:]), file=open(os.environ["LOG"], "a")); sys.exit(32)' \
    > "$GUARD/npm-guard/npm-guard.py"
  local text
  for text in "" python "\$(touch $T/bad)" "/no/existe" "$T/bin" "$T/bin/python"$'\n'"touch $T/bad" "$GUARD/shell.zsh"; do
    print -r -- "$text" > "$GUARD/etc/python"
    person 'npm i a'
    clean
    is "$text|$(checked)" "$text|apple npm --project --named --go-on-32 -- a"
  done
  rm "$GUARD/etc/python"
  person 'npm i a'
  is "$(checked)" 'apple npm --project --named --go-on-32 -- a'
  not test -e "$T/bad"
}

test_works_from_the_repository() {
  install_guard
  person "source ${(qq)REPO}/src/npm-guard/npm-guard.zsh; print \$_npm_guard_folder; LOAD;"
  clean
  is "$OUT" "$REPO/src/npm-guard"
  not test -e "$REPO/src/npm-guard/__pycache__"
}

# --- La Terminal de la persona ---

test_works_with_any_option() {
  install_guard
  local option before
  # Cambian cómo se lee un archivo, cómo se separan las palabras o cuándo se sale por un error
  for option in ksh_arrays sh_word_split no_unset err_return err_exit no_glob glob_subst sh_glob ignore_braces \
    ignore_close_braces csh_junkie_quotes csh_junkie_loops csh_null_glob rc_quotes rc_expand_param extended_glob \
    ksh_glob null_glob no_short_loops posix_builtins posix_identifiers no_function_argzero warn_create_global \
    all_export no_multi_func_def prompt_subst no_prompt_percent posix_strings pipe_fail auto_cd no_equals \
    no_bare_glob_qual local_options no_clobber sh_nullcmd typeset_silent octal_zeroes; do
    person "setopt $option; before=\$(setopt); LOAD; npm i 'a b' ''; npm -w x run '*'; [[ \$before == \"\$(setopt)\" ]] && print igual"
    is "$option|$CODE|$ERR" "$option|0|"
    is "$option|$OUT" "$option|"$'<i><a b><>\n<-w><x><run><*>\nigual'
    is "$option|$(checked)" "$option|npm --project --named -- a b"
    person "setopt $option; LOAD; pnpm install 'a b' ''" ANSWER=10
    is "$option|$CODE|$ERR|$OUT" "$option|0||<install><a b><><--ignore-scripts><--ignore-pnpmfile>"
  done
  for option in sh ksh csh; do
    person "emulate $option; LOAD; npm i 'a b'; npx a"
    is "$option|$CODE|$ERR|$OUT" "$option|0||"$'<i><a b>\n<a>'
    is "$(checked)" $'npm --project --named -- a b\nnpx --exec -- a'
  done
}

test_aliases_do_not_matter() {
  install_guard
  # Como en una Terminal: los alias existen antes de cargar el archivo, y cambian lo que se escribe después
  print -r -- 'alias npm="npm --silent" pnpm="pnpm -r" local=false print=false command=false case=false
alias -g a=false x=false npx=false install=false L="| less" name=false -- --=false' > "$T/aliases"
  person "setopt aliases; source $T/aliases; before=\$(alias; alias -g); LOAD; [[ \$before == \"\$(alias; alias -g)\" ]] || echo cambiaron
eval 'npm i lodash'; eval 'pnpm add lodash'; eval '\\npx b'"
  clean
  is "$OUT" $'<--silent><i><lodash>\n<-r><add><lodash>\n<b>'
  is "$(checked)" $'npm --project --named -- lodash\npnpm --project --named -- lodash\nnpx --exec -- b'
}

test_command_survives_aliases_on_load() {
  install_command
  print -r -- 'alias local=false; alias -g name=false' > "$T/aliases"
  person "setopt aliases; source $T/aliases; LOAD; mac-code-guard '*' 'a b' || mcg '*' 'a b'"
  is "$ERR" ''
  is "$OUT" "|$T/home||2|*|a b"$'\n'"|$T/home||2|*|a b"
}

# Menos las que corren una función de la persona, que necesita las opciones de la persona.
test_every_function_uses_the_options_of_zsh() {
  install_guard
  person 'LOAD; for name in ${(ok)functions[(I)_npm_guard_*]}; do
    [[ $functions[$name] == $'"'\temulate -L zsh\n'"'* ]] || print -r -- $name; done'
  clean
  is "$OUT" $'_npm_guard_behind\n_npm_guard_call\n_npm_guard_launch\n_npm_guard_main\n_npm_guard_steps'
}

test_lazy_nvm_with_any_option() {
  lazy_nvm
  local option
  for option in ksh_arrays sh_word_split no_unset err_return glob_subst no_function_argzero; do
    person "$LAZY_SNIPPET setopt $option; LOAD; npm i 'a b'; npm i '*'; node x"
    is "$option|$CODE|$ERR|$OUT" "$option|0||"$'<i><a b>\n<i><*>\n<x>'
    is "$(checked)" $'npm --project --named -- a b\nnpm --project --named -- *'
  done
}

# --- La Terminal de un agente de programación ---

test_copied_functions_check_and_run() {
  install_guard
  local program
  for program in 'npm i' npx 'pnpm add' pnpx 'pn add' pnx 'bun add' bunx 'yarn add' 'yarnpkg add'; do
    copied "$program 'a b' ''"
    is "$program|$CODE|$ERR" "$program|0|"
    [[ $OUT == *'<a b><>' && $(ran) == ${program%% *}'('?')' ]]
    if [[ $program == yarn* ]]; then is "$(checked)" 'yarn --words -- add a b '; else [[ $(checked) == *' -- a b' ]]; fi
    copied "$program a" ANSWER=1
    is "$program|$CODE|$OUT|$(ran)" "$program|1||"
  done
  copied 'npm run test; print $?; npm i a; npx b; mcg npm-guard revisar c' EXIT=3
  is "$ERR" ''
  is "$OUT" $'<run><test>\n3\n<i><a>\n<b>\nnpm-guard: revisión terminada (no se instaló nada).'
  is "$(checked)" $'npm --project --named -- a\nnpx --exec -- b\nnpm --report -- c'
}

test_copied_functions_without_the_variables() {
  install_guard
  LOST=ninguna copied 'npm i a; mcg npm-guard ayuda > /dev/null; npm i b' EXIT=3
  is "$CODE|$ERR" '3|'
  is "$OUT|$(checked)" $'<i><a>\n<i><b>|npm --project --named -- a\nnpm --project --named -- b'
}

test_copied_functions_with_any_option() {
  install_guard
  local option
  for option in ksh_arrays sh_word_split no_unset err_return err_exit glob_subst no_function_argzero posix_builtins \
    warn_create_global sh_glob csh_junkie_quotes ignore_braces; do
    copied "setopt $option; before=\$(setopt); npm i 'a b' '*'; [[ \$before == \"\$(setopt)\" ]] && print igual"
    is "$option|$CODE|$ERR|$OUT|$(checked)" "$option|0||"$'<i><a b><*>\nigual|npm --project --named -- a b *'
  done
}

test_copied_functions_when_the_guard_is_gone() {
  install_guard
  local program
  for program in npm npx pnpm pnpx pn pnx bun bunx yarn yarnpkg corepack; do
    copied "rm -r ${(qq)GUARD}; $program run 'a b'" EXIT=3
    is "$program|$CODE|$OUT" "$program|3|<run><a b>"
    [[ $ERR == 'npm-guard: '*'así que la orden continúa, sin revisar los paquetes.' && $ERR != *$'\n'* ]]
    install_guard
  done
  copied "rm -r ${(qq)GUARD}; mcg npm-guard permitir a"
  is "$CODE|$OUT|$(ran)" '5||'
  [[ $ERR == *'npm-guard'*'instalarlo'* && $ERR != *$'\n'* ]]
}

test_copied_functions_of_a_lazy_nvm() {
  local first
  for first in 'npm run x' 'npx a' 'node x' 'nvm x'; do
    lazy_nvm
    BEFORE=$LAZY_SNIPPET copied "$first; npm i 'a b'; node y; npx c"
    clean
    is "$(<"$T/loads")" cargado
    [[ $OUT == *$'\n<i><a b>\n<y>\n<c>' ]]
    is "$(checked | tail -2)" $'npm --project --named -- a b\nnpx --exec -- c'
  done
}

test_loading_leaves_only_its_names() {
  install_guard
  person 'zmodload zsh/parameter; now= o= f=${(ok)functions} x=; p=; p=${(ok)parameters}; o=$(setopt; trap; alias); LOAD;
now=(${(ok)functions}); for x in $now; do [[ " $f " == *" $x "* ]] || print -r -- f $x; done
now=(${(ok)parameters}); for x in $now; do [[ " $p " == *" $x "* ]] || print -r -- p $x; done
[[ $o == "$(setopt; trap; alias)" ]] || print cambió'
  clean
  is "$(print -r -- "$OUT" | grep -vE ' _{1,2}npm_guard_')" \
    $'f bun\nf bunx\nf corepack\nf mac-code-guard\nf mcg\nf npm\nf npx\nf pn\nf pnpm\nf pnpx\nf pnx\nf yarn\nf yarnpkg\np MAC_CODE_GUARD'
}

# Lo mismo con cada función y cada clase de línea: ni variables nuevas ni cambios en las de la persona.
test_using_it_leaves_nothing() {
  install_guard
  { lines | cut -d '>' -f 1; print -rl 'mcg npm-guard '{'revisar a','permitir a','quitar a',confiar,'confiar x',proyectos,olvidar,'olvidar x',estado,ayuda} } > "$T/lines"
  local mine
  for mine in '' 'MATCH MBEGIN MEND REPLY reply match mbegin mend word name list'; do
    person 'zmodload zsh/parameter
      lines=("${(@f)$(<$LINES_FILE)}") names=(${=MINE}) line= x= before=
      for x in $names; do typeset -g $x=mío; done
      LOAD; before=(${(k)parameters})
      for line in $lines; do
        eval "$line" > /dev/null
        for x in ${${(k)parameters}:|before}; do print -r -- "$line: quedó $x"; unset $x; done
        for x in $names; do [[ ${(P)x} == mío ]] || print -r -- "$line: cambió $x"; typeset -g $x=mío; done
      done
      print $#lines' LINES_FILE="$T/lines" MINE="$mine"
    is "$OUT" "$(wc -l < "$T/lines" | tr -d ' ')"
  done
}

test_loading_prints_nothing_and_starts_nothing() {
  install_guard
  person 'ulimit -u 0; LOAD; print fin'  # sin poder crear procesos
  clean
  is "$OUT" fin
}

# El plugin de nvm de oh-my-zsh, con «lazy yes»: npm no está en el PATH hasta que se usa una de estas funciones.
LAZY_PLUGIN='
lazy=(nvm node npm npx pnpm pnpx yarn corepack mi-orden)
eval "
  function $lazy {
    for func in $lazy; do
      if (( \$+functions[\$func] )); then
        unfunction \$func
      fi
    done
    source \"\$HOME/nvm.sh\"
    \"\$0\" \"\$@\"
  }
"
'
# La receta que más se copia
LAZY_SNIPPET='
load() { unset -f node nvm npm npx; source "$HOME/nvm.sh"; }
nvm() { load; nvm "$@"; }
node() { load; node "$@"; }
npm() { load; npm "$@"; }
npx() { load; npx "$@"; }
'
lazy_nvm() {
  install_guard
  local program
  mkdir "$T/nvm"
  for program in npm npx pnpm pnpx; do mv "$T/bin/$program" "$T/nvm"; done
  for program in node yarn corepack mi-orden; do cp "$T/nvm/npm" "$T/nvm/$program"; done
  print -r -- "print cargado >> '$T/loads'; PATH=\"$T/nvm:\$PATH\"; nvm() { print nvm \"\$@\"; }" > "$T/home/nvm.sh"
}

test_lazy_nvm_keeps_working() {
  local lazy first
  for lazy in $LAZY_PLUGIN $LAZY_SNIPPET; do
    lazy_nvm
    for first in 'npm run x' 'npx a' 'node x' 'nvm x'; do
      rm -f "$T/loads"
      person "$lazy LOAD; $first; print código \$?; npm i 'a b'; npx c; npm i d; node y; nvm z" EXIT=4
      is "$first|$ERR" "$first|"
      is "$(<"$T/loads")" cargado
      [[ $OUT == *$'\n<i><a b>\n<c>\n<i><d>\n<y>\nnvm z' ]]
      [[ $first == 'nvm x' && $OUT == $'nvm x\ncódigo 0\n'* || $OUT == *$'>\ncódigo 4\n'* ]]
      is "$(checked | tail -3)" $'npm --project --named -- a b\nnpx --exec -- c\nnpm --project --named -- d'
    done
  done
  for first in 'yarn add x' 'yarn dev'; do
    lazy_nvm
    person "$LAZY_PLUGIN LOAD; $first; print código \$?; yarn add 'a b'; npm i d; yarn y" EXIT=4
    is "$first|$ERR|$(<"$T/loads")" "$first||cargado"
    [[ $OUT == '<'*$'>\ncódigo 4\n<add><a b>\n<i><d>\n<y>' ]] || is "$OUT" yarn
    is "$(checked | tail -2)" $'yarn --words -- add a b\nnpm --project --named -- d'
  done
  lazy_nvm
  person "$LAZY_PLUGIN LOAD; corepack yarn add x; print código \$?; corepack pnpm i; npm i d" EXIT=4
  is "$ERR|$OUT" $'|<yarn><add><x>\ncódigo 4\n<pnpm><i>\n<i><d>'
  is "$(<"$T/loads")|$(checked)" $'cargado|yarn --words --by=corepack -- add x
pnpm --project --by=corepack --\nnpm --project --named -- d'
  person "$LAZY_PLUGIN LOAD; npm i a" ANSWER=1
  is "$CODE|$OUT" '1|'
  not test -s "$T/log.real"
}

test_other_functions_of_the_lazy_plugin() {
  lazy_nvm
  person "$LAZY_PLUGIN LOAD; mi-orden x; pnpm i a"
  clean
  is "$OUT|$(checked)" $'<x>\n<i><a>|pnpm --project --named -- a'
}

test_function_of_the_person_is_used_every_time() {
  install_guard
  # Con sus opciones, su nombre y sin la nuestra adentro
  person 'setopt extended_glob
npm() { [[ b == ^a ]] && print -r -- "mía $0"; command npm "$@"; local code=$?; print fin; return $code; }
LOAD; npm i a; print $?; npm i b; whence -w npm' EXIT=5
  is "$ERR" ''
  is "$OUT" $'mía npm\n<i><a>\nfin\n5\nmía npm\n<i><b>\nfin\nnpm: function'
  is "$(checked)" $'npm --project --named -- a\nnpm --project --named -- b'
  person 'setopt extended_glob
yarn() { [[ b == ^a ]] && print -r -- "mía $0 ${YARN_IGNORE_SCRIPTS-no}"; command yarn "$@"; }
LOAD; yarn add a; print $?; yarn dev' EXIT=5 ANSWER=36
  is "$ERR|$OUT|$(checked)" $'|mía yarn true\n<add><a>\n5\nmía yarn no\n<dev>|yarn --words -- add a'
}

test_loading_twice() {
  lazy_nvm
  person "LOAD; source '$GUARD/shell.zsh'; bun add a"
  clean
  is "$OUT|$(checked)" '<add><a>|bun --project --named -- a'
  person "$LAZY_PLUGIN LOAD; source '$GUARD/shell.zsh'; npm i a; source '$GUARD/shell.zsh'; npm i b"
  clean
  is "$OUT|$(checked)" $'<i><a>\n<i><b>|npm --project --named -- a\nnpm --project --named -- b'
  is "$(<"$T/loads")" cargado
}

test_an_older_npm_guard_does_not_check_twice() {
  install_guard
  local old='_npm_guard_run() { print vieja; }; _npm_guard_hint() { false; }; npm() { _npm_guard_run npm "$@" || return 1; command npm "$@"; }'
  person "$old; LOAD; npm i a"
  clean
  is "$OUT|$(checked)" '<i><a>|npm --project --named -- a'
  person "LOAD; $old; npm i a; npx b"
  is "$OUT|$(checked)" $'vieja\n<i><a>\n<b>|npx --exec -- b'
  person "LOAD; $old; npx b" EXIT=4
  is "$CODE" 4
}

test_lazy_nvm_when_its_function_is_lost() {
  # Si la copia deja afuera también lo que empieza con dos _, npm no se puede cargar. Se revisa, y falla como si
  # npm no estuviera instalado. No se queda llamándose a sí misma.
  lazy_nvm
  LOST='_*' BEFORE=$LAZY_SNIPPET copied 'npm i a; print $?; node x'
  is "$CODE|$OUT" '127|127'
  [[ $ERR == *'command not found: npm'*'command not found: node' ]]
  is "$(checked)" 'npm --project --named -- a'
  LOST='_*' BEFORE=$LAZY_SNIPPET copied "PATH=${(qq)T}/nvm:\$PATH; npm i a; node x"  # con node en el PATH, funciona
  clean
  is "$OUT" $'<i><a>\n<x>'
}

test_copied_functions_from_a_folder_with_quotes() {
  install_guard
  mv "$GUARD" "${GUARD/Mac/l\'\'\$(exit) \"M\"\`}"
  GUARD=("$T"/*Guard)
  copied 'npm i a'
  clean
  is "$OUT|$(checked)" '<i><a>|npm --project --named -- a'
}

# --- El comando mac-code-guard ---

# install_command: además, un mac-code-guard.zsh que muestra lo que recibe.
install_command() {
  install_guard
  print -r -- 'print -r -- "$FOO|$HOME|$USER|$#|$1|$2"; exit 4' > "$GUARD/mac-code-guard.zsh"
}

test_copied_mac_code_guard() {
  install_command
  # Los agentes son quienes corren «mac-code-guard --pending» durante la instalación.
  local LOST
  for LOST in '_[^_]*' '_*' ninguna; do
    copied "mac-code-guard --accept 'a b'" FOO=x USER=ana
    is "$CODE|$ERR|$OUT" "4|||$T/home|ana|2|--accept|a b"
  done
  copied 'MAC_CODE_GUARD=/otra; mac-code-guard' USER=ana
  is "$CODE|$ERR|$OUT" "4|||$T/home|ana|0||"
}

test_mac_code_guard_with_any_option() {
  install_command
  local option
  for option in ksh_arrays sh_word_split no_unset err_return err_exit glob_subst no_function_argzero posix_builtins \
    warn_create_global sh_glob csh_junkie_quotes ignore_braces rc_quotes; do
    person "setopt $option; alias print=mal emulate=mal setopt=mal; LOAD; mac-code-guard '*' 'a b' || print sigue"
    is "$option|$ERR|$OUT" "$option|||$T/home||2|*|a b"$'\nsigue'
    person "setopt $option; alias print=mal; LOAD; rm ${(qq)GUARD}/mac-code-guard.zsh; mac-code-guard || print sigue"
    is "$option|$OUT" "$option|sigue"
    [[ $ERR == 'No se encontró mac-code-guard'* ]] || is "$ERR" 'lo que pasó'
    install_command
  done
}

test_mac_code_guard_when_it_is_gone() {
  install_command
  local how
  for how in person copied; do
    $how "rm -r ${(qq)GUARD}; mac-code-guard --check"
    is "$CODE|$OUT" '5|'  # 5: no se pudo revisar
    [[ $ERR == *'mac-code-guard'*'instalarlo'* && $ERR != *$'\n'* ]] || is "$ERR" 'una línea que lo diga'
    install_command
  done
}

test_mac_code_guard_from_a_folder_with_quotes() {
  install_command
  mv "$GUARD" "${GUARD/Mac/l\'\'\$(exit) \"M\"\`}"
  GUARD=("$T"/*Guard)
  copied 'mac-code-guard --check'
  is "$CODE|$ERR|$OUT" "4|||$T/home||1|--check|"
}

# --- npm frenó los scripts ---

test_hint_after_npm_stops_the_scripts() {
  install_guard
  local logs="$T/home/.npm/_logs"
  mkdir -p "$logs"
  print 'x ESTRICTALLOWSCRIPTS' > "$logs/1-debug-0.log"
  person 'npm i a' EXIT=1
  is "$CODE|$OUT" '1|<i><a>'
  [[ $ERR == *'mcg npm-guard permitir <paquete>'*'--ignore-scripts'* ]]
  person 'npm i a'
  is "$ERR" ''
  person 'corepack npm@11 i a' EXIT=1
  is "$CODE|$OUT" '1|<npm@11><i><a>'
  [[ $ERR == *'mcg npm-guard permitir <paquete>'*'--ignore-scripts'* ]]
  person 'pnpm i a; corepack pnpm i a; corepack yarn' EXIT=1
  is "$ERR" ''
  touch -t 202601010000 "$logs/1-debug-0.log"
  person 'npm i a' EXIT=1
  is "$ERR" ''
  print otra > "$logs/2-debug-0.log"
  touch "$logs/1-debug-0.log"
  touch -t 203001010000 "$logs/2-debug-0.log"
  person 'npm i a' EXIT=1
  is "$ERR" ''  # el último no habla de scripts
}

# --- La orden mcg npm-guard ---

# fake_npm: un npm que lee y escribe archivos .npmrc como el de verdad. Gana NPM_CONFIG_CLAVE, después el .npmrc del
# proyecto y al final el de la persona, también con --location=user, que solo cuenta para escribir. Un proyecto puede
# decir hasta cuál es el archivo de la persona. Guardar un valor vacío borra la clave. Responde la versión $VERSION.
fake_npm() {
  rm -f "$GUARD/etc/python"  # hace falta el de verdad: npm-guard.py lee el archivo de la persona
  script npm '
value() { sed -n "s/^$2=//p" "$1" 2>/dev/null | tail -1; }
effective() {
  found=$(eval "echo \"\$NPM_CONFIG_$(echo "$1" | tr a-z- A-Z_)\"")
  [ -n "$found" ] || [ ! -f .npmrc ] || found=$(value .npmrc "$1")
  [ -n "$found" ] || [ "$1" = userconfig ] || found=$(value "$user" "$1")
  echo "$found"
}
user=$(effective userconfig); user=${user:-$HOME/.npmrc}
order="$1 $2"; shift 2 2>/dev/null
case $order in
  "--version "*) echo "${VERSION:-11.19.0}" ;;
  "config get")
    [ -z "$BROKEN" ] || exit 1
    [ "$2" = --location=user ] && set -- "$1"
    for key; do
      [ "$key" = userconfig ] && found=$user || found=$(effective "$key")
      [ $# -eq 1 ] || printf "%s=" "$key"
      echo "${found:-undefined}"
    done ;;
  "config set")
    { grep -v "^${1%%=*}=" "$user"; [ -z "${1#*=}" ] || echo "$1"; } > "$user.new" 2>/dev/null
    mv "$user.new" "$user" ;;
esac'
}
# npmrc [LÍNEA…]: escribe el de la persona. Sin líneas, imprime sus permitidos.
npmrc() {
  (( $# )) || { sed -n 's/^allow-scripts=//p' "$T/home/.npmrc"; return; }
  print -rl -- "$@" > "$T/home/.npmrc"
}

test_allow_and_take_out() {
  install_guard
  fake_npm
  person 'mcg npm-guard permitir esbuild sharp esbuild'
  clean
  is "$(npmrc)" esbuild,sharp
  [[ $OUT == *'ejecutar los scripts'*'esbuild sharp'* ]]
  npmrc 'allow-scripts=a,esbuild@0.21.5,@x/y@1.0.0,sharp' 'min-release-age=7'
  person 'mcg npm-guard quitar esbuild @x/y'
  is "$(npmrc)" a,sharp
  person 'mcg npm-guard quitar no-esta'
  is "$(npmrc)" a,sharp
  [[ $OUT == *'no estaba'* ]]
  person 'mcg npm-guard permitir otro' BROKEN=1  # sin saber qué había, no se escribe
  is "$CODE|$(npmrc)" '1|a,sharp'
  person 'mcg npm-guard quitar a' BROKEN=1
  is "$CODE|$(npmrc)" '1|a,sharp'
  person "mcg npm-guard permitir asterisco '*' a,b"
  is "$CODE|$(npmrc)" '1|a,sharp'
  [[ $ERR == 'npm-guard: «'*'» no es un nombre'* ]]
  person 'mcg npm-guard quitar x,y'
  is "$CODE|$(npmrc)" '1|a,sharp'
  local order
  for order in permitir quitar revisar 'revisar --x'; do
    person "mcg npm-guard $order"
    is "$CODE" 2
    [[ $OUT$ERR == *"uso: mcg npm-guard ${order%% *} <paquete>"* ]]
  done
  is "$(npmrc)" a,sharp
  person 'mcg npm-guard quitar a sharp'
  is "$(<"$T/home/.npmrc")" min-release-age=7
  person 'mcg npm-guard permitir b'
  is "$(npmrc)" b
}

test_a_project_does_not_choose_what_is_allowed() {
  install_guard
  fake_npm
  mkdir "$T/project"
  local -a in_project=("cd ${(qq)T}/project; ")
  npmrc allow-scripts=a,b
  print -rl -- allow-scripts=canvas "userconfig=$T/project/other" > "$T/project/.npmrc"
  person "$in_project mcg npm-guard permitir c; print \$PWD"
  clean
  is "$(npmrc)|${OUT##*/}" "a,b,c|project"
  person "$in_project mcg npm-guard quitar a"
  is "$(npmrc)" b,c
  person "$in_project mcg npm-guard quitar canvas"
  [[ $OUT == *'no estaba'* ]]
  person "$in_project mcg npm-guard estado"
  [[ $OUT == *'permitidos: b, c'* ]]
  not test -e "$T/project/other"
  is "$(<"$T/project/.npmrc")" "allow-scripts=canvas"$'\n'"userconfig=$T/project/other"
  # Una variable también le gana al archivo
  person 'mcg npm-guard permitir d' NPM_CONFIG_ALLOW_SCRIPTS=canvas
  is "$(npmrc)" b,c,d
  person 'mcg npm-guard quitar b' NPM_CONFIG_ALLOW_SCRIPTS=canvas
  is "$(npmrc)" c,d
  # Pero la persona puede tener su archivo en otro lugar
  print allow-scripts=x > "$T/mine"
  person 'mcg npm-guard permitir y' NPM_CONFIG_USERCONFIG="$T/mine"
  is "$(<"$T/mine")|$(npmrc)" 'allow-scripts=x,y|c,d'
}

test_list_that_is_not_understood_does_not_change() {
  install_guard
  fake_npm
  local text
  for text in 'allow-scripts=${LIST}' 'allow-scripts="a' $'allow-scripts=a\\,b' "allow-scripts=a'b"; do
    npmrc $text
    person 'mcg npm-guard permitir c'
    is "$text|$CODE|$OUT|$(<"$T/home/.npmrc")" "$text|1||$text"
    [[ $ERR == 'npm-guard: '*'la lista no cambió'* ]]
  done
  rm "$T/home/.npmrc"
  mkdir "$T/home/.npmrc"
  person 'mcg npm-guard permitir c'
  is "$CODE" 1
  rmdir "$T/home/.npmrc"
  # Lo que escribe la persona a mano, como lo lee npm
  npmrc '# allow-scripts=no' 'allow-scripts=no' ' allow-scripts = "a, b@1"' 'allow-scripts[]=c' '[x]' 'allow-scripts=no'
  person 'mcg npm-guard permitir d'
  clean
  is "$(npmrc | tail -1)" a,b@1,c,d
  # Versiones exactas unidas con ||, y algo que npm no usaría: se conserva
  npmrc 'allow-scripts=p,sharp@1.0.0 || 1.0.1,a b'
  person 'mcg npm-guard permitir c'
  clean
  is "$(npmrc)" 'p,sharp@1.0.0 || 1.0.1,a b,c'
  person 'mcg npm-guard quitar sharp'
  is "$(npmrc)" 'p,a b,c'
  # Sin Python no se sabe qué había
  npmrc allow-scripts=a
  rm "$GUARD/npm-guard/npm-guard.py"
  person 'mcg npm-guard permitir c'
  is "$CODE|$(npmrc)" '1|a'
}

test_review_only() {
  install_guard
  person 'mcg npm-guard revisar a b' NPM_GUARD=off
  clean
  is "$(checked)" 'npm --report -- a b'
  is "$(ran)" ''
  [[ $OUT == *'no se instaló nada'* ]]
  person 'mcg npm-guard revisar a' ANSWER=2
  is "$CODE" 2
  [[ $OUT == *'no se instaló nada'* ]]
  rm "$GUARD/npm-guard/npm-guard.py"
  person 'mcg npm-guard revisar a'
  is "$CODE" 1
  [[ $OUT != *terminada* && $ERR == *'npm-guard: '* ]]
}

test_trust_a_project() {
  install_guard
  person 'mcg npm-guard confiar; mcg npm-guard confiar pnpm; mcg npm-guard trust yarn' NPM_GUARD=off
  clean
  is "$(checked)" $'auto --project --trust\npnpm --project --trust\nyarn --project --trust'
  is "$(ran)" ''
  person 'mcg npm-guard confiar' ANSWER=1
  is "$CODE" 1
  local order
  for order in 'confiar deno' 'confiar npm yarn' 'confiar --x'; do
    person "mcg npm-guard $order"
    is "$CODE|$(checked)" '2|'
    is "$ERR" 'uso: mcg npm-guard confiar [npm|pnpm|bun|yarn]'
  done
  rm "$GUARD/npm-guard/project.py"
  person 'mcg npm-guard confiar'
  is "$CODE" 1
  [[ $ERR == 'npm-guard: '*'no se revisó nada'* ]]
}

test_list_and_forget_projects() {
  install_guard
  person 'mcg npm-guard proyectos; mcg npm-guard projects; mcg npm-guard olvidar; mcg npm-guard forget "mi carpeta"' NPM_GUARD=off
  clean
  is "$(checked)" $'npm --projects\nnpm --projects\nnpm --forget\nnpm --forget mi carpeta'
  is "$(ran)" ''
  local order
  for order in proyectos projects 'olvidar x' forget; do
    person "mcg npm-guard $order" ANSWER=1
    is "$CODE" 1
  done
  for order in 'proyectos x' 'projects --json' 'olvidar a b' 'olvidar ""' 'forget --x'; do
    person "mcg npm-guard $order"
    is "$CODE|$(checked)" '2|'
    [[ $ERR == "uso: mcg npm-guard ${order%% *}"* ]]
  done
  person 'mcg npm-guard olvidar ./--x'
  is "$(checked)" 'npm --forget ./--x'
  rm "$GUARD/npm-guard/project.py"
  for order in proyectos olvidar; do
    person "mcg npm-guard $order"
    is "$CODE|$OUT" '1|'
    [[ $ERR == 'npm-guard: no se encontró Python o npm-guard.py, así que no se '* ]]
  done
}

# fake_yarn VERSIÓN: el yarn que deja npm, que falla si alguien lo corre. Solo se lee qué versión es.
fake_yarn() {
  mkdir -p "$T/lib/node_modules/yarn/bin"
  print -r -- '{"name": "yarn", "version": "'$1'"}' > "$T/lib/node_modules/yarn/package.json"
  print -rl -- '#!/bin/sh' "echo corrió >> '$T/yarn.ran'; exit 1" > "$T/lib/node_modules/yarn/bin/yarn.js"
  chmod +x "$T/lib/node_modules/yarn/bin/yarn.js"
  ln -sfh ../lib/node_modules/yarn/bin/yarn.js "$T/bin/yarn"
}

test_state() {
  install_guard
  fake_npm
  script pnpm 'echo "${PNPM:-11.0.0}"'
  script bun 'echo "${BUN:-1.3.0}"'
  fake_yarn 4.12.0
  print -rl -- 'npmMinimalAgeGate: 10080' 'enableScripts: false' > "$T/home/.yarnrc.yml"
  npmrc min-release-age=7 strict-allow-scripts=true allow-git=root allow-remote=none allow-scripts=a,b
  mkdir -p "$T/home/Library/Preferences/pnpm"
  print 'minimumReleaseAge: 10080' > "$T/home/Library/Preferences/pnpm/config.yaml"
  print -rl -- '[install]' 'minimumReleaseAge = 604800' > "$T/home/.bunfig.toml"
  person 'mcg npm-guard estado'
  clean
  local text
  for text in 'npm 11.19.0' 'mínima de versiones: 7 días' 'permitidos: sí' 'root / none' 'permitidos: a, b' \
    'pnpm 11.0.0: edad mínima: 7 días' 'bun 1.3.0: edad mínima: 7 días' 'antes de instalar: activa' \
    $'\nyarn 4.12: edad mínima: 7 días (scripts de dependencias bloqueados)\n'; do
    [[ $OUT == *"$text"* ]] || { print -r -- "Falta «$text» en: $OUT"; return 1; }
  done
  [[ $OUT != *'esta carpeta'* ]]
  npmrc min-release-age=1 strict-allow-scripts=true
  print 'minimumReleaseAge: 1440' > "$T/home/Library/Preferences/pnpm/config.yaml"
  print -rl -- '[install]' 'minimumReleaseAge = 2592000' > "$T/home/.bunfig.toml"
  person 'mcg npm-guard estado'
  for text in $'mínima de versiones: 1 día\n' 'pnpm 11.0.0: edad mínima: 1 día ' 'bun 1.3.0: edad mínima: 30 días '; do
    [[ $OUT == *"$text"* ]] || { print -r -- "Falta «$text» en: $OUT"; return 1; }
  done
  person 'mcg npm-guard' && is "$OUT" "$OUT"
  person 'mcg npm-guard estado' NPM_GUARD=off
  [[ $OUT == *'antes de instalar: APAGADA'* ]]
  rm "$GUARD/npm-guard/npm-guard.py"
  person 'mcg npm-guard estado'
  [[ $OUT == *'pnpm 11.0.0: edad mínima: no se pudo ver'*'bun 1.3.0: edad mínima: no se pudo ver'* ]]
  [[ $OUT == *$'\nyarn: no se pudo ver\n'* ]]
  [[ $OUT == *'antes de instalar: NO FUNCIONA'* && $OUT != *activa* ]]
}

test_state_claims_nothing_false() {
  install_guard
  fake_npm
  script pnpm 'echo "$PNPM"'
  script bun 'echo "$BUN"'
  person 'mcg npm-guard estado' VERSION=11.18.9 PNPM=10.9.0 BUN=1.2.30
  [[ $OUT == *'npm 11.18.9 no '*'npm install -g npm@11'*'pnpm 10.9.0 no '*'bun 1.2.30 no '* ]]
  [[ $OUT != *'edad mínima'* ]]
  person 'mcg npm-guard estado' VERSION=11.19.0 PNPM=raro BUN=
  [[ $OUT == *'mínima de versiones: ninguna'*'permitidos: no'*'pnpm: no se pudo ver'*'bun: no se pudo ver'* ]]
  rm "$T/bin/"{npm,npx,pnpm,pnpx,pn,pnx,bun,bunx,yarn,yarnpkg}
  person 'mcg npm-guard estado'
  clean
  [[ $OUT == *'npm: no está instalado'*'pnpm: no está instalado'*'bun: no está instalado'*'yarn: no está instalado'* ]]
  [[ $OUT != *'edad mínima'* ]]
}

test_state_of_a_project_with_other_values() {
  install_guard
  fake_npm
  # Dentro de un proyecto, un gestor puede correr su código solo con iniciar: no se inicia ninguno ahí.
  local program real
  for program in npm pnpm bun; do
    [[ ! -e $T/bin/$program ]] || mv "$T/bin/$program" "$T/$program.real"
    script $program '[ "$PWD" = / ] || echo "'$program' en $PWD" >> "$LOG.inside"; exec "'$T/$program.real'" "$@"'
  done
  print -rl -- '#!/bin/sh' 'echo 11.0.0' > "$T/pnpm.real"
  print -rl -- '#!/bin/sh' 'echo 1.3.0' > "$T/bun.real"
  chmod +x "$T/"{pnpm,bun}.real
  npmrc min-release-age=7 strict-allow-scripts=true allow-git=root allow-remote=root allow-scripts=a
  mkdir -p "$T/home/Library/Preferences/pnpm" "$T/project"
  print 'minimumReleaseAge: 10080' > "$T/home/Library/Preferences/pnpm/config.yaml"
  print -rl -- '[install]' 'minimumReleaseAge = 604800' > "$T/home/.bunfig.toml"
  print -rl -- min-release-age=0 allow-scripts=$'\e[2Jcanvas' allow-git=root > "$T/project/.npmrc"
  print 'minimumReleaseAge: 0' > "$T/project/pnpm-workspace.yaml"
  print -rl -- '[install]' 'minimumReleaseAge = 86400' > "$T/project/bunfig.toml"
  fake_yarn 4.12.0
  print 'npmMinimalAgeGate: 10080' > "$T/home/.yarnrc.yml"
  print 'npmMinimalAgeGate: 0' > "$T/project/.yarnrc.yml"
  person "cd ${(qq)T}/project; mcg npm-guard estado"
  clean
  # Arriba lo de la persona, y aparte lo que cambia ahí
  local change='cambia la espera antes de instalar una versión nueva: de 7 días a'
  [[ $OUT == *'mínima de versiones: 7 días'*'permitidos: a'*"  en esta carpeta, "*"project/.npmrc $change ninguna"* ]]
  [[ $OUT == *"project/.npmrc cambia qué puede correr código al instalarse (allow-scripts)"* ]]
  [[ $OUT == *'pnpm 11.0.0: edad mínima: 7 días'*"project/pnpm-workspace.yaml $change ninguna"* ]]
  [[ $OUT == *'bun 1.3.0: edad mínima: 7 días'*"project/bunfig.toml $change 1 día"* ]]
  [[ $OUT == *'yarn 4.12: edad mínima: 7 días'*"  en esta carpeta, "*"project/.yarnrc.yml $change ninguna"* ]]
  not test -e "$T/yarn.ran"
  [[ $OUT != *$'\e'* && $OUT != *canvas* ]]
  [[ ! -e $T/log.inside ]] || { print -r -- "$(<"$T/log.inside")"; return 1; }
}

test_state_reads_bun_as_bun_does() {
  install_guard
  fake_npm
  script bun 'echo 1.3.0'
  local text wanted
  for text wanted in \
    $'[install]\n\tminimumReleaseAge\t=\t604800 # x' '7 días' $'[ install ] # bun\r\nminimumReleaseAge=604_800\r' '7 días' \
    $'minimumReleaseAge = 604800\n[install]' ninguna $'[install]\n[test]\nminimumReleaseAge = 604800' ninguna \
    $'[install.cache]\nminimumReleaseAge = 604800' ninguna $'[install]\n# minimumReleaseAge = 604800' ninguna \
    $'[install]\nminimumReleaseAgeExcludes = 604800' ninguna $'[install]\nminimumReleaseAge = 0' ninguna '' ninguna; do
    print -r -- "$text" > "$T/home/.bunfig.toml"
    person 'mcg npm-guard estado'
    [[ $OUT == *"bun 1.3.0: edad mínima: $wanted ("* ]] || { print -r -- "Mal en: $text. $OUT"; return 1; }
  done
}

test_order_uses_the_functions_of_the_person() {
  lazy_nvm
  fake_npm
  mv "$T/bin/npm" "$T/nvm"
  person "$LAZY_SNIPPET LOAD; mcg npm-guard estado; mcg npm-guard permitir a"
  is "$ERR" ''
  [[ $OUT == *'npm 11.19.0'* ]]
  is "$(npmrc)" a
}

test_help() {
  install_guard
  person 'mcg npm-guard ayuda'
  clean
  local text
  for text in NPM_GUARD=off --no-time-gate revisar confiar proyectos olvidar permitir quitar estado \
     'yarnpkg o corepack'; do [[ $OUT == *"$text"* ]]; done
  not grep -qE 'mac-guard|Diego' <<< "$OUT"
}

# --- Con el npm-guard.py de verdad ---

test_real_program_reviews() {
  install_guard
  rm "$GUARD/etc/python"
  person 'mcg npm-guard revisar git+https://x/y'  # no está en el registro: no hace falta la red para decirlo
  is "$CODE" 0
  [[ $ERR == *'git+https://x/y'*'no se puede revisar'* && $OUT == *'no se instaló nada'* ]]
}
