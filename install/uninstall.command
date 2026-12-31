#!/bin/zsh -f
# Abre el desinstalador en la Terminal. Es lo que abre el botón «Desinstalar…» de la ventana, con la Terminal de Apple: por eso
# termina en .command y se puede ejecutar. Las preguntas, y todo lo que se quita, están en uninstall.zsh.
#
# La Terminal termina la sesión con este archivo y, según sus ajustes, también cierra la ventana: espera a que la persona lea,
# y le dice dónde pegar lo que falte. Mientras corre, el último paso borra esta carpeta: lo de abajo no carga nada más.

program=${0:A:h}/uninstall.zsh
trap : INT  # Ctrl+C es para uninstall.zsh, que dice cómo seguir
/bin/zsh -f "$program"
code=$?
[[ -t 0 ]] || exit $code

[[ ! -e $program ]] || print -r -- "
Esta ventana ya termina. Si falta algo, abre otra con ⌘N. Pega ahí el comando de arriba, o empieza otra vez con este:

  zsh ${(qq)program}
"
print -rn -- 'Aprieta Intro para terminar: '
IFS= read -r
exit $code
