#!/bin/zsh -f
# Desinstala lo que mac-code-guard tiene en la carpeta de la persona, y ofrece terminar o muestra la orden para hacerlo:
#
#   zsh install/uninstall.zsh                        pregunta si se quitan las protecciones de npm, pnpm, bun y yarn
#   zsh install/uninstall.zsh --keep-protections     las deja: siguen funcionando sin mac-code-guard
#   zsh install/uninstall.zsh --remove-protections   deja sus archivos como estaban antes de instalar
#
# Primero pregunta todo: hasta la última respuesta no cambia nada, y se puede salir con Ctrl+C. Después detiene la
# vigilancia y el ícono, quita la línea de ~/.zshrc y borra los datos, menos las copias de los archivos de la persona.
# Si hay que quitar las protecciones y una no se deja, los datos se quedan: ahí dice cómo estaba antes. Correrlo otra vez
# termina el trabajo.
# Lo que es de root lo quita uninstall-root.zsh. En una Terminal, si todo lo demás salió bien y la persona es administradora,
# pregunta si lo corre ahí mismo, con sudo, que es quien pide la contraseña: nunca pasa por aquí. Si no, muestra la orden.
#
# Si hay una alerta abierta, lo dice antes que nada: el registro cuenta qué pasó, y aquí se borra.
#
# Sale con:
#   0  listo. Si el último paso no se hizo aquí, falta la orden que muestra al final, que es del administrador
#   1  algo no se pudo quitar. Dice qué
#   2  la orden está mal escrita, o hay que preguntar y no hay una Terminal. No cambió nada
#   3  hay una alerta abierta y nadie confirmó en una Terminal. No cambió nada
#   130  alguien apretó Ctrl+C. Si ya había empezado a quitar, dice cómo seguir

source "${0:A:h}/shared.zsh" || exit 1

LOG_COPY='mac-code-guard-registro.jsonl'
BACKUPS=$DATA/respaldos

user_config() { /usr/bin/env -i HOME="$HOME" "$PYTHON" -I -B "$INSTALL/user_config.py" "$@"; }

# ask PREGUNTA CÓDIGO: deja la respuesta en REPLY. Si no hay más respuestas, sale con CÓDIGO.
ask() {
  print -rn -- "$1 "
  IFS= read -r REPLY || { print; quit $2 'No cambió nada.' }
}
print_list() { print -rl -- "  - "${^${(f)1}}; }

# save_log: ofrece guardar el registro en un archivo nuevo.
save_log() {
  local place
  while true; do
    ask "¿Dónde guardar una copia del registro? Escribe una ruta, o deja vacío para «~/$LOG_COPY». Con «no», no se guarda:" 3
    [[ $REPLY != [nN][oO] ]] || return 0
    place=${REPLY:-$HOME/$LOG_COPY}
    place=${place/#\~\//$HOME/}
    if [[ $place != /* ]]; then
      print -r -- 'Tiene que ser una ruta completa, o empezar con «~/».'
    elif [[ -e $place || -L $place ]]; then
      print -r -- "Ya hay algo en «${(V)place}». Escribe otra ruta."
    elif "$PYTHON" -I -B "$LIB/events.py" "$DATA" export "$place" 2>/dev/null; then
      print -r -- "Listo: la copia está en «${(V)place}»."
      return 0
    else
      print -r -- "No se pudo guardar en «${(V)place}». Escribe otra ruta."
    fi
  done
}

# confirm_alerts: con una alerta abierta, o si no se puede saber, la persona tiene que confirmar.
confirm_alerts() {
  local alerts
  if alerts=$(state alerts); then
    [[ -n $alerts ]] || return 0
    print -r -- 'Hay alertas abiertas:'
    print_list "$alerts"
  else
    print -r -- 'No se pudo leer si hay una alerta abierta.'
  fi
  print -r -- 'Antes de desinstalar, guarda el registro: cuenta qué pasó, y desinstalar lo borra.'
  [[ -t 0 ]] || quit 3 'No cambió nada: esto lo confirma la persona, en su Terminal.'
  save_log
  ask '¿Seguir y desinstalar? [s/N]' 3
  is_yes "$REPLY" || quit 3 'No cambió nada.'
}

# choose_protections: qué hacer con npm, pnpm, bun y yarn. Deja keep o remove en PROTECTIONS.
choose_protections() {
  [[ -z $PROTECTIONS ]] || return 0
  read_wait || REPLY=7
  print -r -- "npm, pnpm, bun y yarn 4.10 o más nuevo esperan $(days_text $REPLY) antes de instalar una versión nueva, y npm y" \
    'yarn 2 o más nuevo no corren los scripts de los paquetes sin permiso. Eso protege aunque mac-code-guard no esté.'
  ask '¿Quitar también esas protecciones? [s/N]' 2
  PROTECTIONS=keep
  ! is_yes "$REPLY" || PROTECTIONS=remove
}

show_own_list() {
  local own
  [[ -e $OWN_LIST || -L $OWN_LIST ]] || return 0
  if ! own=$(state own "$OWN_LIST"); then
    print -r -- "Tu lista de dominios y archivos está dañada. Si la quieres guardar, copia «$OWN_LIST» antes del último paso."
  elif [[ -n $own ]]; then
    print -r -- 'Esto lo agregaste tú a la lista, y se va con el último paso. Si lo quieres, cópialo:'
    print_list "$own"
  fi
}

# delete_data: los datos, menos las copias de los archivos de la persona. Si las protecciones se quedan, también se queda lo
# que dice cómo estaban antes: sin eso, quien vuelva a instalar ya no las podría quitar.
delete_data() {
  local -a rest stays=("$BACKUPS")
  [[ $PROTECTIONS != keep ]] || stays+=("$DATA/protections.json")
  [[ -e $DATA || -L $DATA ]] || return 0
  [[ -d $DATA && -O $DATA && ! -L $DATA ]] || { bad "«$DATA» no es una carpeta tuya, así que no se borró."; return }
  rest=("$DATA/"*(DN)) rest=(${rest:|stays})
  (( ! $#rest )) || rm -rf -- "${rest[@]}" 2>/dev/null
  rmdir -- "$BACKUPS" "$DATA" 2>/dev/null  # solo si están vacías
  rest=("$DATA/"*(DN)) rest=(${rest:|stays})
  if (( $#rest )); then
    bad "no se pudo borrar todo lo que hay en «$DATA»."
  else
    good 'se borraron el registro y los demás datos.'
  fi
}

# delete_sandbox: la imagen del sandbox en Apple container, y la copia privada que se usa con Colima. El motor no se quita: lo
# puede usar otro programa. Si algo falla solo queda espacio ocupado, así que se dice y se sigue.
delete_sandbox() {
  local copy=$HOME/Library/Caches/mac-code-guard-sandbox said
  local -a container=({/usr/local,/opt/homebrew}/bin/container(N*))
  [[ -z $SYS ]] || container=("$MACGUARD_TEST_ROOT/bin/container"(N*))  # en una prueba, nunca el de verdad
  if [[ -e $copy || -L $copy ]]; then
    rm -rf -- "$copy" 2>/dev/null && good 'se borró la copia de la imagen del sandbox que se usaba con Colima.' ||
      note "no se pudo borrar «$copy», que es la copia de la imagen del sandbox. Puedes borrar esa carpeta."
  fi
  (( $#container )) && [[ -f $CODE/repos/sandbox_remove.py ]] || return 0
  if ! said=$(/usr/bin/env -i HOME="$HOME" "$PYTHON" -I -B "$CODE/repos/sandbox_remove.py" "$container[1]" 2>/dev/null); then
    note 'no se pudo mirar si quedó la imagen del sandbox en Apple container. Solo ocupa espacio. Con «container system start» y «container image list» la ves, y con «container image delete» y su nombre la borras.'
  elif [[ -n $said ]]; then
    good "$said"
    note 'Apple container sigue instalado, porque lo puede usar otro programa. Si armar la imagen le dejó una caché y no la necesitas, se borra con «container builder delete --force».'
  fi
}

# complete CARPETA: tiene lo que uninstall-root.zsh necesita.
complete() {
  local lib=$1/lib name
  [[ -d $lib ]] || lib=$1/src/lib
  for name in "$1/install/"{uninstall,install}-root.zsh "$lib/"{indicators.zsh,own_list.py}; do
    [[ -f $name && -s $name && -r $name ]] || return 1
  done
}

# show_last_step CARPETA: la orden del administrador, para pegarla.
show_last_step() {
  print -r -- "
Falta el último paso, que pide la contraseña de un administrador de la Mac. Pega esto en la Terminal:

  sudo -k /bin/zsh -f ${(qq):-$1/install/uninstall-root.zsh}
"
}

# can_finish CARPETA: el último paso se puede ofrecer aquí. Solo con la copia instalada, y completa: la del clon la pudo
# cambiar otro programa, y correría como root sin que la persona viera la orden.
can_finish() {
  [[ -t 0 && $RESULT == 0 && $1 == "$ROOT_DIR" ]] && is_admin && complete "$1"
}

# last_step: lo del administrador. La copia instalada es la que nadie más pudo cambiar; si está dañada, la de aquí.
# Desde la pregunta, Ctrl+C no puede dejar a la persona sin saber qué falta.
last_step() {
  local folder=$ROOT_DIR code=0 stopped=
  local -a ours=("$ROOT_DIR"(N) "$ROOT_DIR.new"(N) "$PLISTS/$ID."${^AGENTS}.plist(N))
  if (( ! $#ours )) && ! grep -qF '# mac-code-guard' "$SYS/etc/hosts" 2>/dev/null; then
    print -r -- 'No queda nada más que quitar en esta Mac.'
    return
  fi
  complete "$folder" || folder=${INSTALL:h}
  can_finish "$folder" || { show_last_step "$folder"; return }

  trap 'print; show_last_step "$folder"; exit 130' INT
  print -rn -- "
Falta el último paso: quitar el bloqueo de /etc/hosts, los agentes de arranque y la carpeta instalada.
¿Hacerlo ahora? macOS te pedirá la contraseña o la huella. [s/N] "
  IFS= read -r REPLY || { print; REPLY= }
  is_yes "$REPLY" || { show_last_step "$folder"; return }

  trap 'stopped=1' INT  # si uninstall-root.zsh ya empezó, termina igual: lo dice su código
  sudo -k /bin/zsh -f "$folder/install/uninstall-root.zsh" || code=$?
  if (( code == 0 || code == 3 )); then  # con 3 no queda nada en el disco: solo falta que alguien cierre su sesión
    print -r -- 'Listo: mac-code-guard ya no está en esta Mac.'
    return
  fi
  print -r -- $'\nNo se terminó el último paso. Arriba dice por qué.'
  show_last_step "$folder"
  [[ -z $stopped ]] || exit 130
}

PROTECTIONS=
case "$# ${1-}" in
  '0 ') ;;
  '1 --keep-protections') PROTECTIONS=keep ;;
  '1 --remove-protections') PROTECTIONS=remove ;;
  *) quit 2 'Uso: zsh install/uninstall.zsh [--keep-protections | --remove-protections]' ;;
esac
[[ -x $PYTHON ]] || quit 1 'No cambió nada: faltan las Command Line Tools de Apple. Instálalas con «xcode-select --install» y vuelve a correr esto.'

confirm_alerts
[[ -n $PROTECTIONS || -t 0 ]] ||
  quit 2 "No cambió nada: falta decir qué hacer con las protecciones de npm, pnpm, bun y yarn, con --keep-protections \
o --remove-protections."
choose_protections
show_own_list

# Desde aquí cambia algo, y la vigilancia no vuelve sola hasta la próxima sesión. Lo que corre en ese momento puede tener la
# salida en /dev/null: se dice en la de siempre.
exec {screen}>&1
trap 'print -ru $screen -- "
Quedó a medias, y la vigilancia puede estar apagada. Para terminar de desinstalar, corre esto en la Terminal:

  zsh ${(qq):-$INSTALL/uninstall.zsh}
"
exit 130' INT
stop_agents || quit 1 "No se pudo detener esto: $REPLY. Cierra tu sesión, vuelve a entrar y corre esto otra vez. No se borró nada."
good 'se detuvieron la vigilancia, el ícono y la búsqueda de versiones.'

parts=(zshrc)
[[ $PROTECTIONS == keep ]] || parts+=(npm pnpm bun yarn)
needed=
for part in $parts; do
  code=0
  user_config remove --home "$HOME" --part $part || code=$?
  (( code )) || continue
  RESULT=1
  # Solo en los datos dice cómo estaban antes npm, pnpm, bun y yarn. La línea de ~/.zshrc se reconoce sin ellos.
  [[ $part == zshrc && $code == 1 ]] || needed=1
done
if [[ -f $CODE/repos/agent_hooks.py ]] && ! /usr/bin/env -i HOME="$HOME" "$PYTHON" -I -B "$CODE/repos/agent_hooks.py" remove-all; then
  RESULT=1
  needed=1
  bad "no se pudieron quitar los avisos previos de los agentes. No se borraron los datos de mac-code-guard; cuando lo arregles, corre esto otra vez."
fi
if [[ -n $needed ]]; then
  bad "no se pudo deshacer todo lo que se cambió en tus archivos: arriba dice en cuál y por qué. No se borraron los datos de mac-code-guard, porque ahí dice cómo estaban antes. Tienes que poder escribir en esos archivos, y «$DATA» tiene que ser una carpeta tuya. Cuando lo arregles, corre esto otra vez."
else
  delete_data
fi
rm -rf -- "$CACHE" 2>/dev/null || bad "no se pudo borrar «$CACHE»."
delete_sandbox
defaults delete $ID.bar > /dev/null 2>&1  # lo que recuerda el ícono. Si nunca se abrió, no hay nada

if [[ -d $BACKUPS ]]; then
  print -r -- "Las copias de tus archivos, como estaban antes de cada cambio, quedaron en «$BACKUPS». Las de ~/.npmrc y
~/.yarnrc.yml pueden tener contraseñas de npm: cuando ya no las necesites, borra esa carpeta."
fi
print -r -- 'El permiso solo lo puedes quitar tú: en Ajustes → Privacidad y seguridad → Acceso total al disco, elige MacCodeGuard y toca «−».'
print -r -- 'Las Terminales que ya estaban abiertas siguen con lo anterior hasta que las cierres.'
last_step
exit RESULT
