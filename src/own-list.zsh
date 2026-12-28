#!/bin/zsh -f
# Cambia la lista propia y el bloqueo de /etc/hosts. Corre como root, desde la carpeta instalada:
#
#   sudo -k /bin/zsh -f "/Library/Application Support/MacCodeGuard/own-list.zsh" add|remove domain|file VALOR
#
# También acepta apply y clear. Qué hace cada orden y con qué código sale está en lib/own_list.py.
#
# Lo puede abrir cualquier programa, con las variables que quiera, y la persona solo ve que le piden la contraseña.
# Por eso ninguna ruta sale del entorno, tampoco en las pruebas: no usa common.zsh.

PATH=/usr/bin:/bin:/usr/sbin:/sbin
HERE=${0:A:h}

if ! source "$HERE/lib/indicators.zsh" 2>/dev/null || ! PYTHON=$(<"$HERE/etc/python") 2>/dev/null ||
   [[ ! -f $PYTHON || ! -x $PYTHON ]]; then
  print -r -- 'No se cambió nada: a mac-code-guard le falta una parte. Vuelve a instalarlo.'
  exit 3
fi

exec /usr/bin/env -i C2_DOMAINS="$C2_DOMAINS" STARTUP_FILES="$STARTUP_FILES" \
  "$PYTHON" -I -B "$HERE/lib/own_list.py" "$HERE/etc/own-list" /etc/hosts "$@"
