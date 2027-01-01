#!/bin/zsh -f
# El paso de administrador de una instalación, que también es el de cada actualización:
#
#   sudo -k /bin/zsh -f STAGE/install/install-root.zsh STAGE
#
# STAGE es la carpeta que deja build.zsh, con su ruta completa. Cualquier programa de la persona puede cambiarla. Por eso
# primero se copia a una carpeta donde solo escribe root, y todo lo demás se hace con esa copia: revisarla, ponerle dueño
# y permisos, y cambiarla de lugar con la versión instalada. Después van los tres agentes de arranque y el bloqueo de
# /etc/hosts. No enciende ni apaga nada: eso lo hace start.zsh.
#
# Lo que ya estaba en una carpeta del sistema tampoco se usa sin comprobar que solo root pudo cambiarlo, aunque parezca
# nuestro: otro programa pudo dejarlo ahí si esa carpeta alguna vez lo permitió.
#
# La app lanzadora instalada se conserva si no cambió, porque con una nueva macOS olvida su permiso. También lo que eligió
# la persona y lo que actualizó desde la ventana, tal como está: la lista propia, los días de espera, las listas de dominios
# en etc/lists y su manifiesto etc/lists.json. Si algo falla antes del cambio de lugar, todo queda como estaba. Si la Mac se
# apaga a la mitad, correrlo otra vez lo arregla.
#
# Sale con:
#   0  quedó instalado. Una línea dice LAUNCHER=kept o LAUNCHER=replaced si la app es nueva y hay que darle otra vez el
#      permiso para vigilar tu navegador
#   1  no se instaló nada: lo que había quedó como estaba
#   2  la orden está mal escrita
#   3  quedó instalado, pero algo no se pudo hacer. Dice qué
#
# uninstall-root.zsh también carga este archivo, y usa las funciones de la primera parte. Ninguna ruta sale del entorno:
# MACGUARD_TEST_ROOT es para las pruebas, y con ella no corre como root.

setopt extended_glob posix_traps  # con posix_traps, lo que se hace al salir vale también dentro de una función
PATH=/usr/bin:/bin:/usr/sbin:/sbin
umask 022
export LC_ALL=C
zmodload zsh/system
zmodload -F zsh/stat b:zstat

SYS=${MACGUARD_TEST_ROOT:+${MACGUARD_TEST_ROOT:A}/root}
OWNER=0  # quién puede cambiar lo instalado
[[ -z $SYS ]] || OWNER=$EUID

INSTALLED='/Library/Application Support/MacCodeGuard'
ROOT_DIR=$SYS$INSTALLED
NEXT=$ROOT_DIR.new   # aquí se prepara la versión nueva y, después del cambio de lugar, queda la anterior
LOCK=$ROOT_DIR.lock
PLISTS=$SYS/Library/LaunchAgents
HOSTS=$SYS/etc/hosts
TOOLS=$SYS/Library/Developer/CommandLineTools  # es de root. Xcode no: vive en /Applications
ID=dev.maccodeguard
AGENTS=(launcher bar update)
LAUNCHER=MacCodeGuard.app
CHOSEN=(own-list wait-days lists.json)  # lo que eligió la persona o se actualizó, en etc/
CHOSEN_DIRS=(lists)  # y las listas de dominios actualizadas, en etc/lists/
LISTS=(known.txt pass_through.txt suffixes.txt shared_hosting.txt rdap.txt)  # como lists_store.LISTS

NOTHING='No se instaló nada'

fail() {
  print -ru2 -- "$NOTHING: $1"
  exit 1
}

# only_admin: sin MACGUARD_TEST_ROOT hay que ser root, y con ella no se puede. Así SYS nunca queda vacío por error.
only_admin() {
  if (( EUID == 0 )); then
    [[ -z ${MACGUARD_TEST_ROOT+x} ]] || fail 'MACGUARD_TEST_ROOT es solo para las pruebas.'
  else
    [[ -n $SYS ]] || fail 'este paso es del administrador de la Mac. Pega en la Terminal la orden completa, con sudo.'
    [[ -d $SYS ]] || fail "no existe $SYS."
  fi
}

# clean ORDEN…: sin las variables de quien abrió esto.
clean() { /usr/bin/env -i PATH="$PATH" "$@" < /dev/null; }
python() { clean "$PYTHON" -I -B "$@"; }

# trusted RUTA: solo root puede cambiarla. Ni ella ni una carpeta de arriba es un enlace, es de otro o deja escribir a
# los demás. Si no cumple, sale con 1 y deja en REPLY cuál no y por qué, y en REPAIR cómo arreglarlo, si se sabe.
trusted() {
  local part place=$SYS
  local -A info
  for part in '' ${(s:/:)${1#$SYS}}; do
    place=${place%/}/$part REPLY= REPAIR=
    if ! zstat -L -H info -- "$place" 2>/dev/null; then
      REPLY='no existe.'
    elif (( (info[mode] & 8#170000) == 8#120000 )); then
      REPLY='es un enlace a otro lugar.'
    elif (( info[uid] != OWNER )); then
      REPLY='no es de root.' REPAIR="/usr/sbin/chown root ${(qq)place}"  # sin el grupo, que en algunas de macOS es admin
    elif (( info[mode] & 8#022 )); then
      REPLY='deja que otros la cambien.' REPAIR="/bin/chmod go-w ${(qq)place}"
    elif [[ $(/bin/ls -lde -- "$place") == *$'\n'*' allow '*(write|append|delete|add_|chown)* ]]; then
      REPLY='deja que otros la cambien.' REPAIR="/bin/chmod -N ${(qq)place}"
    fi
    [[ -n $REPLY ]] || continue
    REPLY="«$place» $REPLY" REPAIR=${REPAIR:+"Arréglalo con: sudo -k $REPAIR."}
    return 1
  done
}

# trusted_folders: las carpetas donde escriben los pasos de administrador, con la regla de trusted. verify.zsh también la
# usa: si otro puede cambiar una, puede poner lo que quiera en lugar de lo instalado.
trusted_folders() {
  trusted "${ROOT_DIR:h}" && trusted "${HOSTS:h:A}" && { [[ ! -e $PLISTS && ! -L $PLISTS ]] || trusted "$PLISTS" }
}

# must REGLA…: trusted o trusted_folders. Si no se cumple, no sigue, y dice cómo arreglarlo.
must() {
  "$@" || fail "$REPLY Ahí solo debe poder escribir root. $REPAIR Después, vuelve a correr esto."
}

# chosen_lists: en etc/lists solo van las cinco listas, como archivos normales de root. Deja el motivo en REPLY.
chosen_lists() {
  local place name
  for place in "$ROOT_DIR/etc/lists"/*(DN); do
    name=${place:t}
    if (( ! ${LISTS[(Ie)$name]} )); then
      REPLY="«$place» no es una de las cinco listas. Quítalo con: sudo -k /bin/rm -rf ${(qq)place}. Después, vuelve a correr esto."
    elif ! trusted "$place"; then
      REPLY="$REPLY Ahí solo debe poder escribir root. $REPAIR Después, vuelve a correr esto."
    elif [[ ! -f $place ]]; then
      REPLY="«$place» no es un archivo normal. Quítalo con: sudo -k /bin/rm -rf ${(qq)place}. Después, vuelve a correr esto."
    else
      continue
    fi
    return 1
  done
  return 0
}

# require_ours RUTA…: los nombres fijos que usan estos pasos. Lo que ya está ahí tiene que ser un archivo que solo root
# puede cambiar. Si no, lo dejó otro programa mientras una carpeta de arriba lo permitía, y arreglar esa carpeta no lo
# hace nuestro: como root, seguir un enlace es escribir donde ese programa quiera.
require_ours() {
  local place
  for place in "$@"; do
    [[ -e $place || -L $place ]] || continue
    [[ -f $place ]] && trusted "$place" ||
      fail "«$place» no lo dejó mac-code-guard. Quítalo con: sudo -k /bin/rm -rf ${(qq)place}. Después, vuelve a correr esto."
  done
}

# find_python: deja en PYTHON la ruta real del Python de Apple, que solo root puede cambiar.
find_python() {
  PYTHON=$TOOLS/usr/bin/python3
  PYTHON=${PYTHON:A}
  [[ -f $PYTHON && $PYTHON == $TOOLS/* ]] ||
    fail 'faltan las Command Line Tools de Apple. Instálalas con «xcode-select --install» y vuelve a correr esto.'
  must trusted "${TOOLS:h}"
  # Aquí no alcanza con arreglar el permiso: lo que otro pudo cambiar correría como root.
  trusted "$PYTHON" || fail "$REPLY Otro programa pudo cambiar las Command Line Tools de Apple. Quítalas con: \
sudo -k /bin/rm -rf ${(qq)TOOLS}. Instálalas otra vez con «xcode-select --install» y vuelve a correr esto."
  python -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null ||
    fail 'el Python de las Command Line Tools de Apple no funciona o es muy viejo. Actualízalas y vuelve a correr esto.'
}

# lock ARCHIVO SEGUNDOS: toma el turno de ese archivo, que se suelta cuando este programa termina. Falla si lo tiene otro.
lock() {
  require_ours "$1"
  (umask 077; : >> "$1") && zsystem flock -t $2 -- "$1" 2>/dev/null
}

# take_turn: un solo paso de administrador a la vez.
take_turn() {
  lock "$LOCK" 0 ||
    fail 'otra instalación o desinstalación está en marcha. Espera a que termine y vuelve a correr esto.'
}

# without_keys FUNCIÓN ARGUMENTO…: lo que no se puede dejar a medias. Termina con el código de esa función, que hace también lo
# que haya que hacer al salir.
# Con `trap ''` no alcanza para Ctrl-Z: zsh no se detiene, pero lo que abre sí, y zsh lo espera para siempre. Por eso la función
# corre en su propio grupo de procesos, al que la Terminal no le manda ninguna tecla. posix_traps hace falta: con él, zsh ignora
# las teclas hasta que cambia de grupo. Tampoco puede leer lo que se escriba: por eso lo que pregunte algo no recibe nada.
without_keys() {
  trap '' HUP INT QUIT TERM TSTP
  setopt monitor no_bg_nice 2>/dev/null  # es lo que le da su propio grupo. Falla si no hay Terminal, y entonces no hay teclas
  { in_background "$@" < /dev/null >&3 3>&- & } 3>&1 > /dev/null  # ahí zsh diría el número del proceso
  trap - EXIT
  wait $!
  exit
}
in_background() {
  trap '' TTOU  # que pueda escribir en la Terminal también con `stty tostop`
  "$@"
}

# own_list CARPETA ORDEN LISTA: corre el own_list.py de esa carpeta lib/, como own-list.zsh. Imprime lo que diga.
own_list() (
  source "$1/indicators.zsh" || exit 3
  clean C2_DOMAINS="$C2_DOMAINS" STARTUP_FILES="$STARTUP_FILES" "$PYTHON" -I -B "$1/own_list.py" "$3" "$HOSTS" "$2" 2>/dev/null
)

# --- Instalar ---

# Copia STAGE en una carpeta vacía, y dice por qué no si algo no es lo que deja build.zsh. Abre cada archivo una sola vez
# y sin seguir enlaces: si no, otro programa podría cambiar uno por un enlace a un archivo de root, y la copia lo
# mostraría a todos. No lleva permisos especiales, listas de acceso ni atributos.
COPY='
import os, stat, sys

WANTED = {"MacCodeGuard.app", "MacCodeGuard.srchash", "MacCodeGuardBar.app", "MacCodeGuardBar.srchash",
          "VERSION", "install", "launchd", "src"}
OPTIONAL = {"COMMIT"}  # build.zsh no lo deja si no sabe el commit
left = {"archivos": 2000, "bytes": 64 * 1024 * 1024}


def spend(what, amount):
    left[what] -= amount
    if left[what] < 0:
        sys.exit(f"tiene demasiados {what}")


def copy(source, name, target, shown):
    spend("archivos", 1)
    if name.casefold() == "__pycache__" or name.casefold().endswith(".pyc"):  # Python lo correría en vez del código
        sys.exit(f"tiene Python compilado, {shown!a}")
    try:
        here = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=source)
    except OSError:
        sys.exit(f"{shown!a} es un enlace o no se puede abrir")
    info = os.fstat(here)
    if info.st_uid != owner:
        sys.exit(f"{shown!a} es de otra persona")
    if stat.S_ISDIR(info.st_mode):
        os.mkdir(name, 0o755, dir_fd=target)
        there = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=target)
        for child in os.listdir(here):
            copy(here, child, there, f"{shown}/{child}")
    elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
        mode = 0o755 if info.st_mode & stat.S_IXUSR else 0o644
        there = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode, dir_fd=target)
        with open(there, "wb", closefd=False) as file:
            while True:
                piece = os.read(here, 1024 * 1024)
                if not piece:
                    break
                spend("bytes", len(piece))
                file.write(piece)
    else:
        sys.exit(f"{shown!a} no es un archivo normal")
    os.close(there)
    os.close(here)


try:
    stage = os.open(sys.argv[1], os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    owner = os.fstat(stage).st_uid
    names = set(os.listdir(stage))
    for name in sorted(WANTED - names):
        sys.exit(f"le falta {name}")
    for name in sorted(names - WANTED - OPTIONAL):
        sys.exit(f"le sobra {name!a}")
    target = os.open(sys.argv[2], os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    for name in sorted(names):
        copy(stage, name, target, name)
except (OSError, RecursionError) as error:
    reason = getattr(error, "strerror", None) or type(error).__name__
    sys.exit(f"no se pudo copiar ({reason})")
'

# Los tres agentes tienen que abrir solo lo nuestro.
CHECK_PLISTS='
import plistlib, sys
folder, identifier, root = sys.argv[1:]
programs = {
    "launcher": [f"{root}/MacCodeGuard.app/Contents/MacOS/MacCodeGuard"],
    "bar": [f"{root}/MacCodeGuardBar.app/Contents/MacOS/MacCodeGuardBar"],
    "update": ["/bin/zsh", "-f", f"{root}/check-update.zsh"],
}
for name, program in programs.items():
    with open(f"{folder}/{name}.plist", "rb") as file:
        found = plistlib.load(file)
    if found.get("Label") != f"{identifier}.{name}" or found.get("ProgramArguments") != program or "Program" in found:
        sys.exit(1)
'

# El cambio de lugar. Primero todo lo nuevo llega al disco, también los agentes de arranque: si la Mac se apaga después,
# no quedan archivos vacíos.
# Con una versión instalada, macOS cambia las dos carpetas en un solo paso, y siempre hay una completa. La lanzadora que
# se conserva es la misma carpeta de antes, así que pasa a la versión nueva justo antes.
CHANGE_PLACE='
import ctypes, fcntl, os, sys
new, current, kept, *agents = sys.argv[1:]
for place in [os.path.join(folder, name) for folder, _, files in os.walk(new) for name in ["", *files]] + agents:
    part = os.open(place, os.O_RDONLY | os.O_NOFOLLOW)
    os.fsync(part)
    os.close(part)
disk = os.open(new, os.O_RDONLY)
fcntl.fcntl(disk, fcntl.F_FULLFSYNC)
system = ctypes.CDLL(None)
RENAME_SWAP = 2
if kept:
    os.rename(f"{current}/{kept}", f"{new}/{kept}")
if not os.path.lexists(current):
    os.rename(new, current)
elif system.renamex_np(os.fsencode(new), os.fsencode(current), RENAME_SWAP):
    sys.exit(1)
'

# only_root CARPETA: todo lo que tiene son archivos y carpetas que solo root puede cambiar.
only_root() {
  local bad
  bad=$(/usr/bin/find "$1" '(' ! -uid $OWNER -o -perm +7022 -o -acl -o ! '(' -type f -o -type d ')' ')' -print -quit) &&
    [[ -z $bad ]]
}

# signed APP IDENTIFICADOR: está entera y firmada como la deja build.zsh.
signed() {
  local said
  clean /usr/bin/codesign --verify --strict "$1" 2>/dev/null && said=$(clean /usr/bin/codesign -dv "$1" 2>&1) &&
    [[ $'\n'$said$'\n' == *$'\n'"Identifier=$2"$'\n'* && $said == *' flags=0x'[0-9a-f]##'('*runtime*')'* ]]
}

# only_known_files APP: tiene los archivos que deja build.zsh y ninguno más. La firma no alcanza: codesign no mira algunos,
# como .DS_Store y PkgInfo, y cualquiera puede firmar otra vez una app con algo de más adentro.
only_known_files() {
  local -a found=("$1"/**/*(DN)) extra missing
  local -a known=("$1/Contents"{,/Info.plist,/MacOS{,/${1:t:r}},/Resources{,/AppIcon.icns},/_CodeSignature{,/CodeResources}})
  # codesign deja la firma en estos cuando el programa no es un binario, como en las pruebas. Con un binario, `signed` no los
  # acepta.
  local -a detached=("$1/Contents/_CodeSignature/"{CodeDirectory,CodeRequirements,CodeSignature,LaunchConstraintParent})
  extra=(${${found:|known}:|detached}) missing=(${known:|found})
  [[ -f $1/Contents/Resources/AppIcon.icns ]] && (( $#extra + $#missing == 0 ))
}

# complete CARPETA: es una versión que ya se revisó, y que después solo root pudo cambiar. etc/python se escribe al final de
# la revisión, pero cualquiera pudo dejar ahí una carpeta que lo tenga: con un permiso de más, no se usa nada de ella.
complete() { [[ -s $1/etc/python ]] && only_root "$1"; }

# same_launcher: la versión instalada y la que está en $NEXT tienen la misma lanzadora.
same_launcher() {
  local hash=${LAUNCHER:r}.srchash
  [[ -f $ROOT_DIR/$hash && -f $NEXT/$hash && $(<"$ROOT_DIR/$hash") == $(<"$NEXT/$hash") ]]
}

# undo: deja solo la versión instalada. Sirve si algo falló, si una instalación anterior se cortó y al terminar bien.
# La lanzadora que se conserva puede haber quedado en la otra carpeta: vuelve antes de borrarla.
undo() {
  if complete "$NEXT" && same_launcher && [[ -d $NEXT/$LAUNCHER && ! -e $ROOT_DIR/$LAUNCHER ]]; then
    /bin/mv -- "$NEXT/$LAUNCHER" "$ROOT_DIR/$LAUNCHER" || return
  fi
  /bin/rm -rf -- "$NEXT" "$PLISTS/$ID."${^AGENTS}.plist.new
}

# recover: lo que dejó una instalación que se cortó. Si solo quedó la otra carpeta, esa es la versión instalada.
recover() {
  if complete "$NEXT" && [[ ! -e $ROOT_DIR ]]; then
    /bin/mv -- "$NEXT" "$ROOT_DIR" || return
  fi
  undo
}

# prepare_copy STAGE: deja en $NEXT la versión nueva, revisada y con los permisos que tendrá, pero sin etc/.
prepare_copy() {
  local problem item name agent commit
  local -a size
  /bin/mkdir -m 700 -- "$NEXT" || fail "no se pudo escribir en ${NEXT:h}."
  problem=$(python -c "$COPY" "$1" "$NEXT" 2>&1) ||
    fail "la carpeta que dejó build.zsh no sirve: ${problem##*$'\n'}. Compila otra vez."
  [[ $(<"$NEXT/VERSION") == <0-9999>.<0-9999>.<0-9999> ]] || fail 'el archivo VERSION no tiene una versión. Compila otra vez.'
  if [[ -e $NEXT/COMMIT ]]; then
    # Primero el tamaño, con y sin «-dirty»: no se lee un archivo enorme, y $(…) quita los saltos de línea que sobren al final.
    [[ -f $NEXT/COMMIT ]] && zstat -A size +size -- "$NEXT/COMMIT" && (( size[1] == 41 || size[1] == 47 )) &&
      commit=$(<"$NEXT/COMMIT") && [[ $commit == [0-9a-f](#c40)(|-dirty) ]] && (( size[1] == $#commit + 1 )) ||
      fail 'el archivo COMMIT está mal escrito. Compila otra vez.'
  fi
  python -c "$CHECK_PLISTS" "$NEXT/launchd" $ID "$INSTALLED" 2>/dev/null ||
    fail 'los agentes de arranque no son los de mac-code-guard. Compila otra vez.'
  for name agent in MacCodeGuard launcher MacCodeGuardBar bar; do
    signed "$NEXT/$name.app" $ID.$agent ||
      fail "$name.app no está firmada como debe. Compila otra vez."
    only_known_files "$NEXT/$name.app" || fail "$name.app no tiene los archivos que debe. Compila otra vez."
    [[ $(<"$NEXT/$name.srchash") == [0-9a-f](#c64) ]] || fail "$name.srchash está mal escrito. Compila otra vez."
  done

  # En la carpeta instalada, lo de src/ va arriba. No puede traer los dos nombres que pueden no estar ahí todavía: etc/ se crea
  # después, y COMMIT, que ya se revisó, puede faltar.
  for item in "$NEXT/src/"*(DN); do
    [[ ${item:t} != (#i)(etc|commit) && ! -e $NEXT/${item:t} ]] || fail 'a src/ le sobra algo. Compila otra vez.'
    /bin/mv -- "$item" "$NEXT/${item:t}" || fail "no se pudo escribir en $NEXT."
  done
  /bin/rmdir -- "$NEXT/src"
  for name in {mac-code-guard.zsh,check-update.zsh,own-list.zsh,wait-days.zsh,apply-lists.zsh,shell.zsh,clone-guard.zsh,restart-bar.zsh} \
    lib/{common.zsh,indicators.zsh,{own_list,wait_days,browser_watch,npm_guard_state,config_readers,lists_store,list_update,lists_state,lists_info,store,download,advice,tasks}.py} \
    npm-guard/{npm-guard.{zsh,py},{allow_list,in_force,workspaces,project,lockfiles,asked,answers,names,specs,options,yaml_text}.py} \
    npm-guard/{script_words,seals,trusted}.py \
    npm-guard/{yarn{,_run,_order,_plan,_own,_brings,_after,_scripts,_installed,_published,_project},filter}.py \
    repos/{address,activity,advisories,agent_hooks,analysis,analyze,apple_container,apple_installer,autorun,checkout,clone_guard,clone_repo,colima,commands,dependencies,domain_checks,domains,egress,engine,findings,flow,folders,given,image,mentions,net,orders,others,pieces,presentation,programs,protocol,proxy,proxy_server,reader,repo_history,runners,sandbox_info,sandbox_remove,session,settings,shell,signs,texts,update_install,values}.py \
    repos/guest/{checkout,install,installed,isolation,observer,packages,watch}.py \
    repos/sandbox/{Containerfile,image.lock} \
    repos/data/{known,pass_through,rdap,shared_hosting,suffixes}.txt \
    repos/data/lists.json \
    install/{update.command,uninstall{.command,{,-root}.zsh}}; do
    [[ -s $NEXT/$name ]] || fail "falta $name. Compila otra vez."
  done
  own_by_root "$NEXT"
}

# own_by_root RUTA…: de root, y los demás solo leen. Quita lo que se hereda de la carpeta de arriba.
own_by_root() {
  /bin/chmod -R -N "$@" && /bin/chmod -R u=rwX,go=rX "$@" &&
    { [[ -n $SYS ]] || /usr/sbin/chown -R root:wheel "$@" } || fail 'no se pudieron poner los permisos.'
}

install_everything() {
  local name kept=
  if [[ $# != 1 || $1 != /* ]]; then
    print -ru2 -- 'Uso: sudo -k /bin/zsh -f STAGE/install/install-root.zsh STAGE. STAGE es la ruta completa de lo que dejó build.zsh.'
    exit 2
  fi
  only_admin
  trap '' PIPE  # si se cierra la Terminal, que no se corte por no poder escribir un mensaje
  must trusted_folders
  [[ ! -e $ROOT_DIR && ! -L $ROOT_DIR ]] || must trusted "$ROOT_DIR"
  find_python
  take_turn
  trap '/bin/rm -f -- "$LOCK"' EXIT
  trap 'exit 129' HUP
  trap 'exit 130' INT
  trap 'exit 131' QUIT
  trap 'exit 143' TERM
  recover || fail "no se pudo ordenar lo que dejó una instalación que se cortó, en «$NEXT»."
  trap clean_up EXIT

  for name in $AGENTS; do
    [[ ! -d $PLISTS/$ID.$name.plist ]] || fail "$PLISTS/$ID.$name.plist es una carpeta. Quítala y vuelve a correr esto."
  done
  # También la carpeta: si otro escribe en ella, un enlace puede aparecer después de mirar.
  [[ ! -e $ROOT_DIR/etc && ! -L $ROOT_DIR/etc ]] || must trusted "$ROOT_DIR/etc"
  for name in $CHOSEN; do
    [[ -e $ROOT_DIR/etc/$name || -L $ROOT_DIR/etc/$name ]] || continue
    must trusted "$ROOT_DIR/etc/$name"
    [[ -f $ROOT_DIR/etc/$name ]] || fail "$ROOT_DIR/etc/$name no es un archivo normal. Quítalo y vuelve a correr esto."
  done
  for name in $CHOSEN_DIRS; do
    [[ -e $ROOT_DIR/etc/$name || -L $ROOT_DIR/etc/$name ]] || continue
    must trusted "$ROOT_DIR/etc/$name"
    [[ -d $ROOT_DIR/etc/$name ]] || fail "$ROOT_DIR/etc/$name no es una carpeta. Quítalo y vuelve a correr esto."
    chosen_lists || fail "$REPLY"
  done

  prepare_copy "$1"
  if same_launcher && signed "$ROOT_DIR/$LAUNCHER" $ID.launcher && only_root "$ROOT_DIR/$LAUNCHER"; then
    kept=$LAUNCHER
    /bin/rm -rf -- "$NEXT/$LAUNCHER"
  fi
  /bin/mkdir -m 755 -- "$NEXT/etc" && print -r -- "$PYTHON" > "$NEXT/etc/python" || fail "no se pudo escribir en $NEXT."
  if [[ ! -d $PLISTS ]]; then
    /bin/mkdir -m 755 -- "$PLISTS" || fail "no se pudo crear $PLISTS."
    own_by_root "$PLISTS"
  fi
  for name in $AGENTS; do  # launchd solo lee los que terminan en .plist
    /bin/mv -- "$NEXT/launchd/$name.plist" "$PLISTS/$ID.$name.plist.new" || fail "no se pudo escribir en $PLISTS."
    own_by_root "$PLISTS/$ID.$name.plist.new"
  done
  /bin/rm -rf -- "$NEXT/launchd"
  if [[ -d $ROOT_DIR/etc ]]; then
    # Es el turno de own_list.py y de wait_days.py. Lo que alguien cambie desde aquí espera, y llega a la carpeta nueva.
    lock "$ROOT_DIR/etc/own-list.lock" 10 ||
      fail 'alguien está cambiando tu lista de dominios y archivos o los días de espera. Vuelve a correr esto en un momento.'
  fi
  for name in $CHOSEN; do
    [[ -e $ROOT_DIR/etc/$name ]] || continue
    /bin/cp -- "$ROOT_DIR/etc/$name" "$NEXT/etc/$name" && /usr/bin/cmp -s "$ROOT_DIR/etc/$name" "$NEXT/etc/$name" ||
      fail "no se pudo copiar $ROOT_DIR/etc/$name."
  done
  if [[ -d $ROOT_DIR/etc/lists ]]; then
    /bin/mkdir -m 755 -- "$NEXT/etc/lists" || fail "no se pudo escribir en $NEXT."
    for name in $LISTS; do
      [[ -e $ROOT_DIR/etc/lists/$name ]] || continue
      /bin/cp -- "$ROOT_DIR/etc/lists/$name" "$NEXT/etc/lists/$name" &&
        /usr/bin/cmp -s "$ROOT_DIR/etc/lists/$name" "$NEXT/etc/lists/$name" ||
        fail "no se pudo copiar $ROOT_DIR/etc/lists/$name."
    done
  fi
  own_by_root "$NEXT"
  only_root "$NEXT" || fail 'los permisos de la copia no quedaron bien.'
  without_keys change_version "$kept"
}

clean_up() {
  undo || print -ru2 -- "Quedó algo en «$NEXT». Vuelve a correr esto."
  /bin/rm -f -- "$LOCK"
}

# change_version LANZADORA: el cambio de lugar y lo que va después. LANZADORA es la que se conserva, si no cambió.
change_version() {
  local name kept=$1 result=0 said code
  trap clean_up EXIT
  python -c "$CHANGE_PLACE" "$NEXT" "$ROOT_DIR" "$kept" "$PLISTS/$ID."${^AGENTS}.plist.new 2>/dev/null ||
    fail 'no se pudo cambiar de lugar la versión nueva.'
  print -r -- "Quedó instalada la versión $(<"$ROOT_DIR/VERSION") en «$ROOT_DIR»."
  for name in $AGENTS; do
    /bin/mv -f -- "$PLISTS/$ID.$name.plist.new" "$PLISTS/$ID.$name.plist" && continue
    print -ru2 -- "No se pudo poner el agente de arranque $ID.$name en $PLISTS. Vuelve a correr esto."
    result=3
  done
  said=$(own_list "$ROOT_DIR/lib" apply "$ROOT_DIR/etc/own-list")
  code=$?
  if (( code == 0 )); then
    print -r -- 'Los dominios de la lista, los de mac-code-guard y los tuyos, quedaron bloqueados en /etc/hosts.'
  elif [[ $code == 1 && -n $said ]]; then  # sin un motivo, no lo rechazó: falló
    print -r -- "Algo falta en el bloqueo de /etc/hosts. $said"
  else
    print -ru2 -- "No se pudo escribir el bloqueo de dominios en /etc/hosts. $said Vuelve a correr esto."
    result=3
  fi
  if [[ -n $kept ]]; then
    print -r -- 'La app lanzadora no cambió: si ya tenía el permiso de Acceso total al disco, lo conserva.'
    print -r -- 'LAUNCHER=kept'
  else
    print -r -- 'La app lanzadora es nueva: si quieres vigilar tu navegador, hay que darle otra vez el permiso de Acceso total al disco. En Recomendaciones está el paso a paso.'
    print -r -- 'LAUNCHER=replaced'
  fi
  exit result
}

# Va al final, y termina con exit: cuando empieza, zsh ya leyó todo el archivo, y cambiarlo no cambia lo que corre.
[[ $ZSH_EVAL_CONTEXT != toplevel ]] || install_everything "$@"
