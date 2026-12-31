#!/bin/zsh -f
# Abre el desinstalador en la Terminal. Es lo que abre el botón «Desinstalar…» de la ventana, con la Terminal de Apple: por eso
# termina en .command y se puede ejecutar. Las preguntas, y todo lo que se quita, están en uninstall.zsh.

exec /bin/zsh -f "${0:A:h}/uninstall.zsh"
