#!/bin/zsh -f
# Cambia cuántos días esperan npm, pnpm, bun y yarn antes de instalar una versión nueva. Corre como root, desde la carpeta
# instalada:
#
#   sudo -k /bin/zsh -f "/Library/Application Support/MacCodeGuard/wait-days.zsh" DÍAS
#
# Solo guarda el número. Los archivos de npm, pnpm, bun y yarn los cambia después la persona, con
# «mac-code-guard --update-wait». Qué números acepta y con qué código sale está en lib/wait_days.py.
#
# Lo puede abrir cualquier programa, con las variables que quiera, y la persona solo ve que le piden la contraseña.
# Por eso ninguna ruta sale del entorno, tampoco en las pruebas: no usa common.zsh.

PATH=/usr/bin:/bin:/usr/sbin:/sbin
HERE=${0:A:h}

if ! PYTHON=$(<"$HERE/etc/python") 2>/dev/null || [[ ! -f $PYTHON || ! -x $PYTHON ]]; then
  print -r -- 'No se cambió nada: a mac-code-guard le falta una parte. Vuelve a instalarlo.'
  exit 3
fi

exec /usr/bin/env -i "$PYTHON" -I -B "$HERE/lib/wait_days.py" "$HERE/etc/wait-days" set "$@"
