# Indicadores de «Contagious Interview», la campaña que llega en ofertas de trabajo falsas. Los programas de Python los leen
# del entorno.
# Las listas van separadas por espacios; los patrones son expresiones regulares que valen
# para zsh y para Python.
#
# De dónde salió cada una está en docs/indicadores.md. Una señal lleva parte de una ruta: un nombre suelto también aparece
# en archivos normales.

export C2_DOMAINS='rg-telemetry.sbs th-updates.sbs real-tumble.pro businesshire.top nvidiasdk.fly.dev'

# De Cloudflare: las comparten muchos sitios. Se suman las que respondan los dominios.
export C2_IPS_STATIC='172.67.202.187 104.21.85.56 2606:4700:3031::6815:5538 2606:4700:3034::ac43:cabb
  104.21.13.29 172.67.132.122 2606:4700:3037::6815:d1d 2606:4700:3036::ac43:847a'

# Un servidor propio de BeaverTail e InvisibleFerret: nadie más lo usa.
export C2_IPS_FAMILY='172.86.93.139'

export EXT_NAMES='Google Drive Offline'  # la de verdad se llama Google Docs Offline

# Opciones con las que otro programa controla un navegador o le carga una extensión.
export BROWSER_FLAGS=' --?(remote-debugging-port|remote-debugging-pipe|load-extension|disable-extensions-except)([ =]|$)'

# Lo que muestra la orden de un proceso del malware, también con una ruta relativa: «python3 .n2/pay».
export MALWARE_PROCESS='/Library/Caches/[0-9a-f]{6,}( |$)|\.local/bin/[A-Za-z0-9]{8,}/bin/node'
MALWARE_PROCESS+='|[/ ]\.n2/(pay|bow|mlip)|[/ ]\.(npl|sysinfo|npc|linvidia)( |$)'
MALWARE_PROCESS+='|[/ ]\.vscode/(\.mod|pad0|brw0|mc0|(mod|pad|brw|mc)\.so)( |$)'

# Archivos de inicio de la terminal, dentro del HOME: se vigila cada cambio.
export STARTUP_FILES='.zshenv .zprofile .zshrc .zlogin .zlogout .bash_profile .bash_login .bashrc .profile .config/fish/config.fish'

# Archivos de las otras familias: los primeros, dentro del HOME.
export FAMILY_HOME_FILES='.n2 .npl .sysinfo .npc .myvars .linvidia .pyp
  .vscode/mod.so .vscode/pad.so .vscode/brw.so .vscode/mc.so .vscode/.mod .vscode/pad0 .vscode/brw0 .vscode/mc0
  Library/LaunchAgents/com.avatar.update.wake.plist'
export FAMILY_SYSTEM_FILES='/var/tmp/nvidia.pkg'
export FAMILY_PACKAGE='com.nvidiahpc.pkg'  # el paquete falso de NVIDIA con el que llega BeaverTail
