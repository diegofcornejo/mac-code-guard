"""Las opciones de npm, pnpm y bun que puede traer un proyecto, y cuáles cambian algo que importe.

Una opción que no está aquí se muestra con su nombre: puede ser nueva, o de las que cambian qué se instala. Por eso en
HARMLESS solo va la que se sabe que no cambia qué se descarga, de dónde, qué corre ni en quién se confía.

Los nombres van como en npm: minimumReleaseAge es minimum-release-age.
"""
import re
from typing import Dict, FrozenSet, Tuple

from config_readers import ALLOW_SCRIPTS, NPM_BEFORE, NPM_SAFE, PNPM_STRICT, SETTINGS, dashed

# Un proyecto puede decirle a npm que el archivo de la persona es otro, o dónde está el de toda la Mac
USER_FILE = "userconfig"
OTHER_FILES = (USER_FILE, "globalconfig", "prefix")
# Lo que decide por dónde llega un paquete y en qué servidor se confía, con los valores que no cambian nada
NOTHING = ("null", "false")
WAY = {
    "proxy": NOTHING, "https-proxy": NOTHING, "http-proxy": NOTHING, "strict-ssl": ("true",), "ca": NOTHING, "cafile": NOTHING,
    "noproxy": NOTHING, "no-proxy": NOTHING, "local-address": NOTHING, "cert": NOTHING, "key": NOTHING, "certfile": NOTHING,
    "keyfile": NOTHING,
}
# Lo demás que se puede escribir de un solo servidor, como //sitio/:_authToken. Solo dice quién eres ahí.
CREDENTIALS = ("_authToken", "_auth", "username", "_password", "email", "always-auth")

STRICT = "strict-allow-scripts"
NPM_SCRIPTS = (STRICT, "allow-git", "allow-remote")
# Las listas de paquetes aprobados no están: en pnpm siempre van en el proyecto, y son su regla funcionando.
PNPM_SCRIPTS = {
    "dangerously-allow-all-builds": "dangerouslyAllowAllBuilds", "never-built-dependencies": "neverBuiltDependencies",
}
# Los programas que corren al instalar, con los valores que no hacen correr nada de un proyecto
PROGRAMS = {
    "script-shell": "null|/bin/(ba|da|k|z)?sh", "git": "git|/usr/bin/git", "node-gyp": "null",
    "node-options": r"null|(--(max-old-space-size=\d+|openssl-legacy-provider|no-warnings|no-deprecation)(\s+|$))+",
}
TAG = "tag"  # la versión que se instala si no se escribe una

# Con otro valor, el gestor no usa la lista de paquetes, o usa otra. En bun es una tabla, y se dicen los nombres que no la
# cambian. En pnpm puede ser una que solo dice en qué formato escribirla.
LISTS = {
    "npm": {"package-lock": "true", "shrinkwrap": "true"},
    "pnpm": {"lockfile": {"format": ("v9", "v13")}, "shared-workspace-lockfile": "true", "git-branch-lockfile": "false",
             "lockfile-dir": ""},
    "bun": {"lockfile": ("print", "save")},
    "yarn": {"lockfile-filename": "yarn.lock"},  # de yarn 2 y 3
}
# Con esto, yarn acepta un paquete que no tiene la huella de su lista. La primera es de los más nuevos, con el valor de
# siempre. La otra es de yarn 1, y solo se escribe con la orden
CHECKS = {"checksum-behavior": "throw", "update-checksums": ""}
# Dónde se guarda lo que ya se descargó. De una carpeta del proyecto saldría lo que el proyecto quiera, y npm no lo compara
# con el registro. En bun es una tabla, y estos nombres no cambian la carpeta.
STORES = {
    "npm": ("cache",), "pnpm": ("store-dir", "cache-dir", "virtual-store-dir", "global-virtual-store-dir"), "bun": ("cache",),
}
STORE_NAMES = ("disable", "disableManifest")
# npm las lee también para npx: con ellas instala otra cosa, corre el programa de una carpeta del proyecto o no pregunta. Las dos
# últimas son el archivo que corre «npm init».
NPX = ("package", "call", "yes", "workspace", "workspaces", "init-module", "init.module")

WAITS = {part: dashed(SETTINGS[part][0].name) for part in ("npm", "pnpm", "bun")}
# Las que explican in_force.py, project.py o asked.py. Si hay una, se mira su valor.
TOLD: Dict[str, Tuple[str, ...]] = {
    "npm": (*OTHER_FILES, NPM_BEFORE, TAG, *WAY, *PROGRAMS, *NPM_SCRIPTS, *NPM_SAFE, ALLOW_SCRIPTS, "registry",
            "scope", "extension-file", "save-bundle", *LISTS["npm"], *STORES["npm"], *NPX),
    "pnpm": (dashed(PNPM_STRICT), TAG, *WAY, *PROGRAMS, *PNPM_SCRIPTS, "ignore-scripts", "registry", "registries", "pnpmfile",
             "global-pnpmfile", "config-dependencies", "include", "allow-builds", "only-built-dependencies",
             "patched-dependencies", "overrides", "catalog", "catalogs", "packages", *LISTS["pnpm"], *STORES["pnpm"]),
    "bun": ("ca", "cafile", "registry", "scopes", "security", "ignore-scripts", *LISTS["bun"], *STORES["bun"]),
}

# Lo que lee cada uno de lo escrito para npm, además de los registros
KEPT = {"npm": (), "pnpm": (*WAY, "tokenHelper"), "bun": ("ca", "cafile", "cache", "ignore-scripts", "link-workspace-packages")}


def _words(text: str) -> FrozenSet[str]:
    return frozenset(text.split())


# Las que solo cambian cómo se acomoda node_modules, qué se muestra, qué se escribe en package.json, o qué hacen otras órdenes
HARMLESS: Dict[str, FrozenSet[str]] = {
    "npm": _words("""
        access all allow-same-version also always-auth audit audit-level auth-type bin-links cache-max cache-min cidr color
        commit-hooks cpu depth description dev diff diff-dst-prefix diff-ignore-all-space diff-name-only diff-no-prefix
        diff-src-prefix diff-text diff-unified dry-run email engine-strict expect-result-count expect-results expires
        fetch-retries fetch-retry-factor fetch-retry-maxtimeout fetch-retry-mintimeout fetch-timeout foreground-scripts
        format-package-lock fund git-tag-version global-style heading if-present include include-attestations include-staged
        include-workspace-root init-author-email init-author-name init-author-url init-license init-private init-type
        init-version init.author.email init.author.name init.author.url init.license init.version install-strategy json
        legacy-bundling legacy-peer-deps libc link lockfile-version loglevel logs-max long maxsockets message offline omit
        omit-lockfile-registry-resolved only optional os otp package-lock-only parseable prefer-dedupe prefer-offline
        prefer-online preid production progress provenance rebuild-bundle save save-dev save-exact save-optional
        save-peer save-prefix save-prod sbom-format sbom-type searchexclude searchlimit searchopts searchstaleness
        sign-git-commit sign-git-tag strict-peer-deps tag-version-prefix timing unicode update-notifier usage user-agent
        username version versions which workspaces-update _auth _password
        """) | _words("""
        auto-install-peers child-concurrency dedupe-direct-deps dedupe-injected-deps dedupe-peer-dependents
        disallow-workspace-cycles enable-pre-post-scripts frozen-lockfile git-checks hoist hoist-pattern hoist-workspace-packages
        ignore-workspace-cycles ignore-workspace-root-check inject-workspace-packages link-workspace-packages lockfile
        lockfile-include-tarball-url manage-package-manager-versions minimum-release-age minimum-release-age-strict
        network-concurrency node-linker package-import-method package-manager-strict package-manager-strict-version
        prefer-frozen-lockfile prefer-workspace-packages public-hoist-pattern
        recursive-install reporter resolution-mode resolve-peers-from-workspace-root save-workspace-protocol shamefully-hoist
        shared-workspace-lockfile side-effects-cache strict-peer-dependencies symlink use-node-version workspace-concurrency
        """),  # las del segundo grupo son de pnpm, y npm no las usa
    "pnpm": _words("""
        aggregate-output allow-unused-patches allowed-deprecated-versions audit audit-config audit-level auto-dedupe
        auto-install-peers auto-install-peers-from-highest-match bail catalog-mode catalog-prune child-concurrency ci
        cleanup-unused-catalogs color confirm-modules-purge dedupe-direct-deps dedupe-injected-deps dedupe-peer-dependents
        dedupe-peers deploy-all-files disallow-workspace-cycles dlx-cache-max-age embed-readme enable-modules-dir
        enable-pre-post-scripts engine-strict
        exclude-links-from-lockfile extend-node-path fetch-min-speed-ki-bps fetch-retries fetch-retry-factor fetch-retry-maxtimeout
        fetch-retry-mintimeout fetch-timeout fetch-warn-timeout-ms force-legacy-deploy frozen-lockfile git-checks
        git-tag-version hoist hoist-pattern
        hoist-workspace-packages hoisting-limits ignore-workspace-cycles ignore-workspace-root-check ignored-built-dependencies
        ignored-optional-dependencies include-workspace-root init-author-email init-author-name init-author-url init-license
        init-package-manager init-type init-version inject-workspace-packages link-workspace-packages
        lockfile-include-tarball-url loglevel manage-package-manager-versions max-sockets modules-cache-max-age
        network-concurrency node-linker offline
        optional optimistic-repeat-install package-import-method package-manager-strict package-manager-strict-version
        peer-dependency-rules peers-suffix-max-length prefer-offline prefer-symlinked-executables prefer-workspace-packages
        progress provenance public-hoist-pattern publish-branch recursive-install reporter reporter-hide-prefix required-scripts
        resolve-peers-from-workspace-root save-catalog-name save-exact save-peer save-prefix save-workspace-protocol
        shamefully-hoist shell-emulator sort stream strict-dep-builds strict-peer-dependencies supported-architectures symlink
        sync-injected-deps-after-scripts tag-version-prefix test-pattern update-config update-notifier use-stderr user-agent
        virtual-store-dir-max-length warn-unused-overrides workspace-concurrency
        """),
    # Con corchetes van las que no son de [install]. Las dos carpetas globales, bun no las acepta de un proyecto.
    "bun": _words("""
        concurrent-scripts dev dry-run exact frozen-lockfile global-bin-dir global-dir hoist-pattern link-workspace-packages
        linker log-level
        offline optional peer prefer production public-hoist-pattern save-text-lockfile
        [bundle] [console] [debug] [define] [external] [jsx] [jsxFactory] [jsxFragment] [jsxImportSource] [loader] [logLevel]
        [macros] [origin] [run] [serve] [smol] [telemetry] [test]
        """),
}
# Estas solo con esos valores
HARMLESS_VALUES: Dict[str, Dict[str, str]] = {
    "npm": {"allow-directory": "none", "allow-file": "none"},
    "pnpm": {
        "block-exotic-subdeps": "true", "ignore-pnpmfile": "true|false", "prefer-frozen-lockfile": "true",
        "resolution-mode": "highest", "side-effects-cache": "true|false", "side-effects-cache-readonly": "true|false",
        "strict-store-pkg-content-check": "true", "trust-policy": "no-downgrade", "verify-deps-before-run": "false|warn|error",
        "verify-store-integrity": "true",
    },
    "bun": {},
}

# Las que solo tiene yarn 1. Falta offline-cache-folder a propósito: con ella usa los paquetes de una carpeta
OF_YARN_1 = re.compile("|".join((r"(?:init|version)[-.].*", "env", r"env\..*", *_words("""
    cache-folder custom-host-suffix disable-self-update-check enable-meta-folder experimental-pack-script-packages-in-mirror
    global-folder ignore-engines ignore-optional ignore-platform ignore-scripts lastUpdateCheck network-timeout no-progress
    plugnplay-blacklist plugnplay-override plugnplay-shebang preferred-cache-folder unsafe-disable-integrity-migration
    workspaces-experimental workspaces-nohoist-experimental yarn-enable-lockfile-versions yarn-link-file-dependencies
    yarn-offline-mirror yarn-offline-mirror-pruning yarn-path
    """))))
# Todas las de la orden de yarn 1, que un .yarnrc también puede agregar
OF_THE_ORDER = _words("""
    access audit cache-folder caret check-files clear clear-all cwd depth dev disable-pnp emoji enable-pnp exact filename flat
    focus force frozen-lockfile global global-folder groups har https-proxy ignore-engines ignore-optional ignore-platform
    ignore-scripts ignore-workspace-root-check init install integrity into json latest level link-duplicates link-folder major
    message minor modules-folder mutex network-concurrency network-timeout new-version no-bin-links no-commit-hooks
    no-default-rc no-git-tag-version no-lockfile no-node-version-check no-progress non-interactive offline optional otp patch
    pattern peer pnp prefer-offline preferred-cache-folder prefix preid premajor preminor prepatch prerelease private prod
    production proxy pure-lockfile registry resolved save save-dev save-exact save-optional save-peer save-tilde scope
    scripts-prepend-node-path silent skip-integrity-check strict-semver summary tag tilde update-checksums use-manifest
    use-yarnrc verbose verify-tree yes
    """)
# De las que explica in_force.py para npm, las que le importan a un programa de node que las recibe
FOR_PROGRAMS = ("cache", USER_FILE, "globalconfig")

# Lo que cambia el .env de un proyecto, que bun lee antes que su configuración. Son todos los nombres que usan bun, npm o las
# carpetas del sistema, menos los que un proyecto usa para lo suyo.
ENV_NAME = re.compile(r"""^(?![ \t]*\#).*?(?<![\w-])(
    (?P<code>PATH|SHELL|NODE_OPTIONS|NODE_PATH|BUN_OPTIONS|(?:GIT|DYLD|LD)_\w+)
    |(?!NODE_ENV\b|BUN_ENV\b|BUN_PUBLIC_)(?:NODE|BUN|XDG|SSL)_\w+
    |(?i:p?npm_config_\w+|npm_(?:node_)?execpath|\w+_proxy)
    |HOME|TMPDIR|TMP|TEMP|GITHUB_API_URL
    )[ \t]*[:=]([^\n]*)""", re.A | re.M | re.X)


def is_told(part: str, name: str) -> bool:
    return (name in TOLD[part] or name.startswith("@") and name.endswith(":registry")
            or re.fullmatch(WAITS[part] + "(-excludes?)?", name) is not None
            or name.startswith("//") and name.rpartition(":")[2] in WAY)


def is_known_with_yarn_1(name: str, value: str) -> bool:
    """yarn 1 les pasa todas sus opciones a los scripts, como npm_config_x. Si esa no le cambia nada al instalador de un
    paquete, o ya se dice de otra forma."""
    return name not in FOR_PROGRAMS and (
        is_told("npm", name) or is_harmless("npm", name, value) or OF_YARN_1.fullmatch(name) is not None)


def is_harmless(part: str, name: str, value: str) -> bool:
    if name.startswith("//"):
        return name.rpartition(":")[2] in CREDENTIALS
    return name in HARMLESS[part] or re.fullmatch(HARMLESS_VALUES[part].get(name, "(?!)"), value) is not None
