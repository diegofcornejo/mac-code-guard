# Registro de cambios

## 1.0.0 — 2026-12-28

### Qué cambia para ti

mac-code-guard vigila tu Mac y te avisa si aparece algo del malware que llega en ofertas de trabajo falsas. Un ícono en la barra de menú te dice de un vistazo si todo está limpio; desde ahí abres una sola ventana con todo: el estado, el registro, lo que se vigila, las recomendaciones y los ajustes.
npm-guard protege lo que instalas con npm, pnpm, bun y yarn: espera unos días antes de dejar entrar una versión recién publicada, y te dice si un paquete trae malware conocido. Con yarn 1, en una Terminal con npm-guard solo corren los scripts de instalación de los paquetes permitidos, como esbuild, sharp y prisma. Si otro paquete necesita el suyo, npm-guard te dice cuál y cómo permitirlo al terminar la instalación.
Puedes elegir cuántos días esperar (1, 3, 7, 14 o 30) en «Ajustes». En «Recomendaciones» ves cómo está cada navegador y LuLu, un cortafuegos gratuito de otro proyecto. En «Qué vigila» están los proyectos en que confías, y puedes quitar uno.
Después de instalar, cierra las Terminales que tenías abiertas: en ellas yarn no se revisa. Algunos proyectos en que ya confiabas van a preguntar una vez más.

### Detalles técnicos

- Vigilancia cada 10 segundos de conexiones, procesos y archivos de inicio de la Terminal, y cada 5 minutos de todo lo demás: arranque automático, extensiones y perfiles del navegador, tareas de VS Code, proxy, DNS y certificados.
- App lanzadora con Acceso total al disco, y app del ícono con avisos, registro y la lista de lo que se vigila.
- Bloqueo en `/etc/hosts` de los dominios conocidos, y lista propia de dominios y archivos.
- Protección de npm, pnpm, bun y yarn contra paquetes recién publicados y malware conocido.
- Revisión de los paquetes que se nombran, y de cada proyecto la primera vez que se instala: qué código corre, qué protecciones cambia y si trae malware conocido.
- Una ventana con cinco secciones: Estado, Registro, Qué vigila, Recomendaciones y Ajustes. La abren el ícono y las notificaciones.
- Junto a la versión se ve de qué commit salió, para compararlo con el del repositorio.
- npm-guard se pone delante de `yarn` y `yarnpkg`, y de los gestores que corre `corepack`. Con yarn 1 hace que yarn instale sin correr scripts, y después corre él los de los paquetes permitidos.
- Con malware conocido se muestran los paquetes con lo que cuenta su reporte de OSV y dónde leerlo.
- `status.json` dice qué partes no pudo mirar la última revisión, para que «Estado» distinga lo que falta de lo que no se sabe.
- Búsqueda diaria de versiones con `git fetch`, sin permisos especiales.
