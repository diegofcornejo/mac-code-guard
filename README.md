# mac-code-guard

**Idioma / Language:** Español · [English](#english)

**En esta página:** [Instalar](#instalar) · [Qué hacer ante una alerta](#qué-hacer-ante-una-alerta) · [Más información](#más-información)

> **¿Hay una alerta en la pantalla, o el ícono está rojo?** Desconecta la Mac de internet, no escribas contraseñas en ella y
> no borres nada. Desde otro equipo, cambia tus contraseñas y cierra tus sesiones.
> [Aquí están los pasos.](#qué-hacer-ante-una-alerta)

mac-code-guard vigila tu Mac y te avisa si aparece algo del malware que llega en ofertas de trabajo falsas para
desarrolladores: alguien se hace pasar por reclutador y te pide clonar un repositorio o instalar un paquete. Es un ataque
conocido, llamado «Contagious Interview».

**Lo que hace:**

- Revisa tu Mac todo el tiempo: conexiones, programas y archivos de inicio cada 10 segundos, y todo lo demás cada 5 minutos.
- Revisa los paquetes que instalas con npm, pnpm, bun y yarn, antes de que se instalen.
- Espera unos días antes de instalar una versión recién publicada (los días los eliges tú).
- Bloquea los dominios de malware conocidos en `/etc/hosts`.
- Actualiza las listas de dominios desde «Protecciones › Listas», sin esperar una versión nueva, y pide la contraseña de macOS solo al aplicar. También busca un dominio en las cinco listas y te avisa en «Estado» si hay listas nuevas.
- Por defecto ningún paquete puede correr scripts de instalación por su nombre: eliges cada uno en «Protecciones › Listas» o con `mcg npm-guard permitir`.
- Revisa las extensiones, los perfiles y los puentes de tus navegadores si enciendes «Vigilar tu navegador» en «Recomendaciones». Instalar no pide el permiso de Acceso total al disco: solo se necesita para eso.
- Analiza la dirección de un repositorio antes de clonarlo, en una máquina desechable, y te dice si conviene.
- Antes de un `git clone` de un dueño desconocido, te pregunta si lo analizas en la máquina desechable, lo clonas una vez, confías en ese dueño o cancelas.
- Cuando hay una versión nueva, «Estado» y «Ajustes › Versión» muestran un botón «Instalar…» que la instala en la Terminal, con tu contraseña o tu huella.

**npm-guard viene encendido.** Puedes cambiarlo en «Ajustes › General» o con `mcg npm-guard disable`,
`mcg npm-guard enable` y `mcg npm-guard status`. Al apagarlo, dejan de revisarse las instalaciones y Yarn 1
puede ejecutar scripts de cualquier paquete sin esperar. No se cambian los ajustes propios de los gestores.

**Lo que no hace:**

- No es un antivirus: busca las señales conocidas y los cambios que conviene mirar. Un malware nuevo puede pasar.
- No borra ni detiene nada: te avisa, y tú decides.
- No revisa todo lo que se instala ni todo el sistema: [aquí están sus límites](docs/como-funciona.md#lo-que-no-puede-hacer).
- No le avisa a nadie más: las alertas se quedan en tu Mac.

![Una alerta de mac-code-guard, con el ícono en rojo](docs/images/alerta.png)

![Ejemplo de la CLI 1.8.0: se activa la pregunta en Ajustes › Sandbox, se revisan dos avisos críticos, los hooks y la cobertura, se cancela la clonación y se desactiva la pregunta desde la Terminal](docs/images/clone-guard.gif)

### Antes de clonar

Con la pregunta antes de clonar activa, un `git clone` o un `gh repo clone` de un dueño desconocido te dice primero de quién es y te deja analizarlo en la máquina desechable. El análisis revisa el repositorio antes de que bajes nada y, al terminar, te pregunta si lo clonas igual.

En la Terminal, una barra muestra la etapa actual, no el tiempo restante. El informe empieza por la recomendación.
Las tablas separan la gravedad de los avisos de OSV del estado de cada comprobación. Si hay hooks de Git o versiones
recientes, verás los archivos y comandos disponibles o los paquetes y sus fechas. Las líneas de evidencia llevan `│`.

Puedes elegir `--summary` (predeterminado), `--quiet`, `--verbose`, `--full` o `--json`, filtrar con `--severity` y quitar color o iconos con `--no-color` y `--no-icons`. También se respeta `NO_COLOR`. La ventana «Repositorios» presenta la misma estructura.

En «Estado» se ve si está activa, en la fila «Pregunta antes de clonar (clone-guard)». Se activa o se apaga en
«Ajustes › Sandbox», o desde la Terminal:

```zsh
mac-code-guard clone-guard enable
mac-code-guard clone-guard disable
mac-code-guard clone-guard status
```

Todos los comandos están en [Cómo funciona](docs/como-funciona.md#los-comandos).

## Instalar

Necesitas macOS 14 o más nueva y ser administrador de la Mac. Abre la Terminal y pega esto:

```zsh
git clone https://github.com/diegofcornejo/mac-code-guard.git "$HOME/mac-code-guard" && zsh "$HOME/mac-code-guard/install.zsh"
```

Mira que la Mac esté lista, busca malware conocido antes de pedirte la contraseña, compila e instala. Si algo no está bien, se
detiene y dice qué hacer. Al final se abre la ventana de mac-code-guard: ahí confirmas los avisos, si hay, y pulsas «Terminar la
instalación».

- **¿Prefieres ir paso por paso, o no eres administrador?** Sigue la [instalación manual](docs/instalacion-manual.md).
- **¿Usas un agente de programación?** Dale la [instalación con agente](docs/instalacion-con-agente.md).

No hace falta una cuenta de GitHub ni dar el permiso de Acceso total al disco. Si quieres que revise tus navegadores, enciende
«Vigilar tu navegador» en «Recomendaciones», que muestra el paso a paso.

## Qué hacer ante una alerta

Una alerta pone el ícono en rojo y abre una ventana que no se cierra sola. Haz esto, en este orden:

1. **Desconecta la Mac de internet.** Apaga el Wi-Fi y quita el cable de red, si tienes uno. Abre esta página en otro equipo,
   por ejemplo tu teléfono.
2. **No escribas contraseñas** en esa Mac, aunque te las pida.
3. **No borres ni desinstales nada.** Borrar el repositorio o el archivo no basta, y se lleva lo que explica qué pasó. Fuera de
   esa Mac, anota de dónde salió: la dirección del repositorio, los mensajes de quien te lo mandó y los comandos que corriste.
4. **Mira qué encontró.** Haz clic en el ícono, un candado en la barra de menú, y elige «Abrir mac-code-guard…». A la
   izquierda abre «Registro» y elige la alerta. Si hay varias, mira cada una. Márcala como revisada solo si se cumplen las
   tres cosas:
   - Su «Qué hacer» empieza con «Si lo hiciste tú» o «Si lo pusiste tú».
   - Fuiste tú, o es de tu trabajo, y no tienes ninguna duda.
   - No te lo pidieron en una entrevista, una oferta de trabajo o una página web. Así engañan a la gente para que lo haga ella
     misma.

   Si era la única, o todas eran así, eso es todo: puedes conectar la Mac otra vez.
5. **Si no fuiste tú, si te lo pidieron así o si dudas, protege tus cuentas.** Hazlo desde otro equipo que esté limpio,
   nunca desde esa Mac:
   - Cierra todas tus sesiones y cambia tus contraseñas. Empieza por las cuentas que abren otras: el correo y la cuenta de
     Apple.
   - Después anula lo que había en la Mac, y crea otros nuevos: los tokens de GitHub o GitLab y de npm, las llaves SSH y las
     llaves de la nube.
   - Si tenías una billetera de criptomonedas, pasa los fondos a una nueva, con una frase nueva creada en ese otro equipo. La
     frase de antes ya no es segura.
6. **Para limpiar la Mac de forma segura, bórrala y vuelve a instalar macOS.** Si es de una empresa, habla primero con su equipo
   de seguridad, antes de borrarla: puede necesitar lo que hay en ella. Conserva tus documentos. No conserves programas,
   scripts, archivos de inicio, extensiones del navegador ni proyectos tal como están: un repositorio se clona otra vez.

Estos pasos siguen lo que recomiendan
[Atlassian](https://www.atlassian.com/blog/bitbucket/disrupting-contagious-interview),
[Gridinsoft](https://blog.gridinsoft.com/crashstealer-mac-removal/) y
[Malwarebytes](https://www.malwarebytes.com/blog/threat-intel/2026/03/infiniti-stealer-a-new-macos-infostealer-using-clickfix-and-python-nuitka).
Los tokens de npm y clonar otra vez los proyectos son consejos de mac-code-guard.

- **¿Cerraste la ventana de la alerta?** Sigue en «Registro»: haz clic en el ícono y elige «Abrir mac-code-guard…».
- **¿Dice «Ya no se ve»?** Haz lo mismo. Al desconectar la Mac se corta una conexión, pero lo que la abrió puede seguir ahí.
  Márcala como revisada solo cuando sepas qué fue y ya esté resuelto.
- **¿Habla de un archivo de inicio, como `~/.zshrc`?** No abras otra Terminal: lo que hay ahí correría otra vez.
- **¿Habla de un navegador que abriste tú o tu agente para una prueba?**
  [Aquí dice qué hacer.](docs/como-funciona.md#navegadores-abiertos-por-una-prueba-o-un-agente)
- **¿Averiguaste que es una falsa alarma?** Cuéntala en [el repositorio](https://github.com/diegofcornejo/mac-code-guard),
  sin contraseñas ni llaves.
  [Lee esto antes de copiar el registro.](docs/como-funciona.md#antes-de-mandarle-el-registro-a-alguien) Se corrige en una
  versión nueva. Si estás seguro, puedes conectar la Mac otra vez. El ícono sigue en rojo hasta esa versión, o hasta que
  marques la alerta como revisada.

**¿El ícono está amarillo?** No es una emergencia. Haz clic en él y elige «Abrir mac-code-guard…». En «Registro», elige cada
línea sin revisar y lee «Qué hacer». Si no reconoces lo que dice, no lo borres: averigua de dónde salió. Si usas un agente,
pídele que te explique el aviso, sin borrar ni correr nada. Si no lo logras, trátalo como una alerta. Si es un CAMBIO que no
reconoces, tampoco abras otra Terminal.
[Aquí se explica cada tipo.](docs/como-funciona.md#qué-significa-cada-tipo)

**¿El ícono está naranja?** La Mac no está protegida del todo. Haz clic en él: si sale «Ver qué falta…», ahí
[terminas la instalación](docs/como-funciona.md#falta-terminar-la-instalación). Si no, la vigilancia parece detenida:
[aquí dice qué hacer](docs/como-funciona.md#la-vigilancia-parece-detenida).

**¿Un cuadro te pide la contraseña, tú no pulsaste nada y tu agente no te avisó justo antes?** No la escribas: no es de
mac-code-guard. Hay malware que roba contraseñas con cuadros falsos.

## Más información

- [Cómo funciona](docs/como-funciona.md): qué revisa, qué significa cada aviso, tu propia lista y sus límites.
- [Instalación manual](docs/instalacion-manual.md): todos los pasos de instalar, actualizar y desinstalar.
- [Indicadores](docs/indicadores.md): qué señales busca y de dónde salieron.
- [Desarrollo](docs/desarrollo.md): cómo probar un cambio y publicar una versión.
- [Registro de cambios](CHANGELOG.md).

---

## English

**On this page:** [Install](#install) · [What to do when you get an alert](#what-to-do-when-you-get-an-alert) · [More information](#more-information)

> **Is there an alert on screen, or is the icon red?** Disconnect the Mac from the internet, don't type passwords on it, and
> don't delete anything. From another device, change your passwords and sign out of your sessions.
> [Here are the steps.](#what-to-do-when-you-get-an-alert)

mac-code-guard watches your Mac and warns you when something shows up from the malware that arrives in fake job offers for
developers: someone poses as a recruiter and asks you to clone a repository or install a package. It's a known attack, called
"Contagious Interview".

**What it does:**

- Checks your Mac all the time: connections, programs, and startup files every 10 seconds, and everything else every 5
  minutes.
- Checks the packages you install with npm, pnpm, bun, and yarn, before they're installed.
- Waits a few days before installing a newly published version (you choose how many).
- Blocks known malware domains in `/etc/hosts`.
- Updates the domain lists from "Protections › Lists", without waiting for a new version, and asks for your macOS password only when applying them. It also searches a domain in the five lists and tells you in "Status" whether there are new lists.
- By default no package can run install scripts by name: you choose each one in "Protections › Lists" or with `mcg npm-guard permitir`.
- Checks your browser extensions, profiles, and bridges if you turn on "Watch your browser" in "Recommendations". Installing doesn't ask for Full Disk Access: it's only needed for that.
- Analyzes a repository address before cloning it, in a disposable machine, and tells you whether to clone it.
- Before a `git clone` from an unknown owner, asks whether to analyze it in the disposable machine, clone it once, trust that owner, or cancel.
- When a new version is available, "Status" and "Settings › Version" show an "Install…" button that installs it in the Terminal, with your password or Touch ID.

**npm-guard is on by default.** Use Settings › General or `mcg npm-guard disable`, `mcg npm-guard enable`
and `mcg npm-guard status`. Turning it off stops automatic checks and lets Yarn 1 run any package's install
scripts without waiting. Package managers' own settings stay unchanged.

**What it doesn't do:**

- It's not an antivirus: it looks for known signs and changes worth reviewing. New malware can slip past.
- It doesn't delete or stop anything: it warns you, and you decide.
- It doesn't check everything that gets installed or your whole system: [here are its limits](docs/como-funciona.md#lo-que-no-puede-hacer).
- It doesn't tell anyone else: alerts stay on your Mac.

![A mac-code-guard alert, with the red icon](docs/images/alerta.png)

![CLI 1.8.0 demo: enable the prompt in Settings › Sandbox, review two critical advisories, Git hooks and coverage, cancel cloning, then turn off the prompt in Terminal](docs/images/clone-guard.gif)

### Before cloning

With the pre-clone prompt on, a `git clone` or `gh repo clone` from an unknown owner first tells you who it is and offers to analyze it in the disposable machine. The analysis checks the repository before anything is downloaded and, when it finishes, asks whether to clone it anyway.

"Status" shows whether it is on, in the row "Pregunta antes de clonar (clone-guard)". Turn it on or off in "Settings ›
Sandbox", or from the Terminal:

```zsh
mac-code-guard clone-guard enable
mac-code-guard clone-guard disable
mac-code-guard clone-guard status
```

All commands are in [How it works](docs/como-funciona.md#los-comandos).

### Install

You need macOS 14 or newer and an administrator account on the Mac. Open the Terminal and paste this:

```zsh
git clone https://github.com/diegofcornejo/mac-code-guard.git "$HOME/mac-code-guard" && zsh "$HOME/mac-code-guard/install.zsh"
```

It checks that the Mac is ready, looks for known malware before asking for your password, then builds and installs. If something
is wrong, it stops and tells you what to do. At the end the mac-code-guard window opens: review the notices there, if any, and
click "Terminar la instalación" (Finish the installation). The app and its messages are in Spanish.

- **Would you rather go step by step, or aren't you an administrator?** Follow the
  [manual installation](docs/instalacion-manual.md).
- **Do you use a programming agent?** Give it the [installation with an agent](docs/instalacion-con-agente.md).

No GitHub account is required, and you don't have to give it Full Disk Access. If you want it to check your browsers, turn on
"Watch your browser" in "Recommendations", which shows the step by step.

### What to do when you get an alert

An alert turns the icon red and opens a window that doesn't close on its own. Do this, in this order:

1. **Disconnect the Mac from the internet.** Turn off Wi-Fi and unplug the network cable if you have one. Open this page on
   another device, like your phone.
2. **Don't type passwords** on that Mac, even if it asks for them.
3. **Don't delete or uninstall anything.** Deleting the repository or the file isn't enough, and it takes away what explains
   what happened. Away from that Mac, write down where it came from: the repository address, the messages from whoever sent
   it to you, and the commands you ran.
4. **Look at what it found.** Click the icon — a padlock in the menu bar — and choose "Open mac-code-guard…". On the left,
   open "Log" and choose the alert. If there are several, look at each one. Mark it as reviewed only if all three are true:
   - Its "What to do" starts with "If you did it" or "If you put it there".
   - It was you, or it's from your work, and you have no doubt.
   - Nobody asked you to do it in an interview, a job offer, or a web page. That's how they trick people into doing it
     themselves.

   If it was the only one, or they were all like that, that's it: you can reconnect the Mac.
5. **If it wasn't you, if they asked you to do it that way, or if you're unsure, protect your accounts.** Do it from another
   device that's clean, never from that Mac:
   - Sign out of all your sessions and change your passwords. Start with the accounts that open others: email and your Apple
     account.
   - Then revoke what was on the Mac and create new ones: GitHub or GitLab and npm tokens, SSH keys, and cloud keys.
   - If you had a cryptocurrency wallet, move the funds to a new one, with a new phrase created on that other device. The old
     phrase is no longer safe.
6. **To clean the Mac safely, erase it and reinstall macOS.** If it's from a company, talk to its security team first, before
   erasing: they may need what's on it. Keep your documents. Don't keep programs, scripts, startup files, browser extensions,
   or projects as they are: a repository gets cloned again.

These steps follow what's recommended by
[Atlassian](https://www.atlassian.com/blog/bitbucket/disrupting-contagious-interview),
[Gridinsoft](https://blog.gridinsoft.com/crashstealer-mac-removal/) and
[Malwarebytes](https://www.malwarebytes.com/blog/threat-intel/2026/03/infiniti-stealer-a-new-macos-infostealer-using-clickfix-and-python-nuitka).
The npm tokens and cloning projects again are mac-code-guard's own advice.

- **Did you close the alert window?** It's still in "Log": click the icon and choose "Open mac-code-guard…".
- **Does it say "It's gone now"?** Do the same. Disconnecting the Mac cuts a connection, but what opened it may still be
  there. Mark it as reviewed only when you know what it was and it's resolved.
- **Does it mention a startup file, like `~/.zshrc`?** Don't open another Terminal: what's in there would run again.
- **Does it mention a browser that you or your agent opened for a test?**
  [Here's what to do.](docs/como-funciona.md#navegadores-abiertos-por-una-prueba-o-un-agente)
- **Did you figure out it was a false alarm?** Report it in [the repository](https://github.com/diegofcornejo/mac-code-guard),
  without passwords or keys.
  [Read this before copying the log.](docs/como-funciona.md#antes-de-mandarle-el-registro-a-alguien) It gets fixed in a new
  version. If you're sure, you can reconnect the Mac. The icon stays red until that version, or until you mark the alert as
  reviewed.

**Is the icon yellow?** It's not an emergency. Click it and choose "Open mac-code-guard…". In "Log", choose each unreviewed
line and read "What to do". If you don't recognize what it says, don't delete it: find out where it came from. If you use an
agent, ask it to explain the notice, without deleting or running anything. If you can't, treat it as an alert. If it's a
CHANGE you don't recognize, don't open another Terminal either.
[Here's what each type means.](docs/como-funciona.md#qué-significa-cada-tipo)

**Is the icon orange?** The Mac isn't fully protected. Click it: if you see "Ver qué falta…" (See what's left), that's where you
[finish the installation](docs/como-funciona.md#falta-terminar-la-instalación). If not, the watchdog looks stopped:
[here's what to do](docs/como-funciona.md#la-vigilancia-parece-detenida).

**Does a dialog ask for your password when you didn't click anything and your agent didn't warn you right before?** Don't
type it: it's not mac-code-guard. There's malware that steals passwords with fake dialogs.

### More information

- [How it works](docs/como-funciona.md): what it checks, what each notice means, your own list, and its limits.
- [Manual installation](docs/instalacion-manual.md): every step to install, update, and uninstall.
- [Indicators](docs/indicadores.md): what signals it looks for and where they came from.
- [Development](docs/desarrollo.md): how to test a change and publish a version.
- [Changelog](CHANGELOG.md).
