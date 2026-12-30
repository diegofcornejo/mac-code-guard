"""Lo que pidió alguna vez, en cualquier versión, cada paquete que la instalación permitía de fábrica: es lo que pueden buscar
sus instaladores. Preguntarlo cada vez serían 14 MB entre todos. La tabla la escribe tools/update-names.py.

Los que empiezan igual van juntos: @esbuild/{linux-x64 win32-x64} son @esbuild/linux-x64 y @esbuild/win32-x64.
"""
import re
from typing import List

NAMES = {
    "@prisma/client": """@prisma/cli @prisma/client-runtime-utils @prisma/engines-version pkg-up prisma prisma2 ts-toolbelt
        typescript""",
    "@prisma/engines": """@prisma/debug @prisma/engines-version @prisma/fetch-engine @prisma/get-platform execa""",
    "@swc/core": """@swc/core-{android-arm-eabi android-arm64 darwin darwin-arm64 darwin-x64 freebsd-x64 linux
        linux-arm-gnueabihf linux-arm64-gnu linux-arm64-musl linux-ppc64-gnu linux-s390x-gnu linux-x64-gnu linux-x64-musl win32
        win32-arm64-msvc win32-ia32-msvc win32-x64-msvc} @node-rs/helper @swc/counter @swc/helpers @swc/types mkdirp neon-cli
        node-fetch npmlog progress request true-case-path ts-node""",
    "bcrypt": """@mapbox/node-pre-gyp bindings nan node-addon-api node-gyp-build node-pre-gyp nodeunit""",
    "esbuild": """@esbuild/{aix-ppc64 android-arm android-arm64 android-x64 darwin-arm64 darwin-x64 freebsd-arm64 freebsd-x64
        linux-arm linux-arm64 linux-ia32 linux-loong64 linux-mips64el linux-ppc64 linux-riscv64 linux-s390x linux-x64
        netbsd-arm64 netbsd-x64 openbsd-arm64 openbsd-x64 openharmony-arm64 sunos-x64 win32-arm64 win32-ia32 win32-x64}
        esbuild-{android-64 android-arm64 darwin-64 darwin-arm64 freebsd-64 freebsd-arm64 linux-32 linux-64 linux-arm
        linux-arm64 linux-loong64 linux-mips64le linux-ppc64le linux-riscv64 linux-s390x netbsd-64 openbsd-64 sunos-64
        windows-32 windows-64 windows-arm64}""",
    "fsevents": """bindings nan node-pre-gyp""",
    "prisma": """@prisma/{bar cli-engine composer composer-cli composer-prisma-cloud compute-sdk config credentials-store dev
        engines management-api-sdk orm-family-sql orm-framework orm-postgres orm-target-postgres orm-toolchain studio-core
        studio-core-licensed} @manypkg/tools @vercel/detect-agent better-result better-sqlite3 cross-spawn dotenv esbuild
        esbuild-register execa fs-extra fsevents mysql2 open postgres prisma-cli-core prisma-cli-engine require-onct semver
        source-map-support ts-pattern typescript""",
    "sharp": """@img/sharp-{darwin-arm64 darwin-x64 freebsd-wasm32 libvips-darwin-arm64 libvips-darwin-x64 libvips-linux-arm
        libvips-linux-arm64 libvips-linux-ppc64 libvips-linux-riscv64 libvips-linux-s390x libvips-linux-x64
        libvips-linuxmusl-arm64 libvips-linuxmusl-x64 linux-arm linux-arm64 linux-ppc64 linux-riscv64 linux-s390x linux-x64
        linuxmusl-arm64 linuxmusl-x64 wasm32 webcontainers-wasm32 win32-arm64 win32-ia32 win32-x64} @sharpen/sharp-{darwin-arm64
        darwin-x64 libvips-darwin-arm64 libvips-darwin-x64 libvips-linux-arm libvips-linux-arm64 libvips-linux-x64
        libvips-linuxmusl-arm64 libvips-linuxmusl-x64 linux-arm linux-arm64 linux-x64 linuxmusl-arm64 linuxmusl-x64 win32-ia32
        win32-x64} @img/colour array-flatten bindings bluebird caw color detect-libc fs-copy-file-sync got nan node-addon-api
        npmlog prebuild-install request semver simple-get tar tar-fs tunnel-agent""",
}


def asked_by(name: str) -> List[str]:
    """Vacío si no es uno de esos paquetes."""
    apart = re.sub(r"(\S+){(.+?)}", lambda one: " ".join(one[1] + end for end in one[2].split()), NAMES.get(name, ""), flags=re.S)
    return apart.split()
