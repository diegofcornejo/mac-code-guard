#!/bin/zsh -f
# Aplica las listas de dominios que preparó list_update.py. Corre como root, desde la carpeta instalada:
#
#   sudo -k /bin/zsh -f "/Library/Application Support/MacCodeGuard/apply-lists.zsh" STAGE
#
# STAGE es la carpeta temporal que dejó `list_update.py prepare`, con lists/ y lists.json. Antes de cambiar nada se
# vuelve a validar todo; qué hace y con qué código sale está en lib/list_update.py.
#
# Lo puede abrir cualquier programa, con las variables que quiera, y la persona solo ve que le piden la contraseña.
# Por eso ninguna ruta sale del entorno, tampoco en las pruebas: no usa common.zsh.

PATH=/usr/bin:/bin:/usr/sbin:/sbin
umask 022
HERE=${0:A:h}

if (( $# != 1 )) || [[ -z $1 || $1 == -* ]]; then
  print -r -- 'Uso: sudo -k /bin/zsh -f .../apply-lists.zsh STAGE. STAGE es la carpeta que preparó la ventana.'
  exit 2
fi

if ! PYTHON=$(<"$HERE/etc/python") 2>/dev/null || [[ ! -f $PYTHON || ! -x $PYTHON ]]; then
  print -r -- 'No se cambió nada: a mac-code-guard le falta una parte. Vuelve a instalarlo.'
  exit 3
fi

exec /usr/bin/env -i "$PYTHON" -I -B "$HERE/lib/list_update.py" apply "$1" "$HERE"
