"""Pruebas de options.py. Correr con: zsh tests/run.zsh options.py"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src" / "npm-guard"), str(ROOT / "src" / "lib")]
from options import ENV_NAME, HARMLESS, HARMLESS_VALUES, TOLD, is_harmless, is_told  # noqa: E402

# Todas las de npm 11.19, de definitions.js
OF_NPM = """
    _auth access all allow-same-version allow-directory allow-file allow-git allow-remote allow-scripts also audit audit-level
    auth-type before bin-links browser ca cache cache-max cache-min cafile call cert cidr color commit-hooks cpu
    dangerously-allow-all-scripts depth description dev diff diff-ignore-all-space diff-name-only diff-no-prefix diff-dst-prefix
    diff-src-prefix diff-text diff-unified dry-run editor engine-strict expect-result-count expect-results expires fetch-retries
    fetch-retry-factor fetch-retry-maxtimeout fetch-retry-mintimeout fetch-timeout force foreground-scripts format-package-lock
    fund git git-tag-version global globalconfig global-style heading https-proxy if-present ignore-scripts include
    include-staged include-workspace-root include-attestations init-author-email init-author-name init-author-url init-license
    init-module init-type init-version init-private init.author.email init.author.name init.author.url init.license init.module
    init.version install-links install-strategy json key legacy-bundling legacy-peer-deps libc link local-address location
    lockfile-version loglevel logs-dir logs-max long name maxsockets message min-release-age min-release-age-exclude node-gyp
    node-options noproxy offline omit omit-lockfile-registry-resolved only orgs optional os otp package package-lock
    package-lock-only pack-destination packages parseable allow-scripts-pending allow-scripts-pin prefer-dedupe prefer-offline
    prefer-online prefix preid production progress provenance provenance-file proxy read-only rebuild-bundle registry
    replace-registry-host save save-bundle save-dev save-exact save-optional save-peer save-prefix save-prod sbom-format sbom-type
    scope scopes packages-all packages-and-scopes-permission orgs-permission password token-description script-shell searchexclude
    searchlimit searchopts searchstaleness shell shrinkwrap sign-git-commit sign-git-tag strict-peer-deps strict-allow-scripts
    strict-ssl tag tag-version-prefix timing umask unicode update-notifier usage user-agent userconfig version versions viewer
    which workspace workspaces workspaces-update yes
""".split()
# Las que no se explican una por una: se muestran con su nombre
SHOWN = {
    "npm": """allow-directory allow-file allow-scripts-pending allow-scripts-pin browser editor force global install-links location logs-dir name orgs orgs-permission pack-destination packages packages-all
        packages-and-scopes-permission password provenance-file read-only replace-registry-host scopes shell token-description
        umask viewer""".split(),
    "pnpm": """auth-config bin config-dir dir editor enable-global-virtual-store enable-pnp execution-env extra-bin-paths extra-env
        force frozen-store git-branch-lockfile-name global-bin-dir global-dir global-pkg-dir ignore-compatibility-db
        minimum-release-age-ignore-missing-time modules-dir named-registries node-download-mirrors node-version npmrc-auth-file
        only-built-dependencies-file package-configs package-extensions package-manager-registries patches-dir pm-on-fail
        pnpr-server python remote-cache remote-side-effects-cache runtime-on-fail save-types state-dir tasks trust-lockfile
        trust-policy-exclude trust-policy-ignore-after unsafe-perm use-node-version userconfig virtual-store-only
        workspace-dir""".split(),
    "bun": "auto global-store [env] [preload] [install.x] una-nueva".split(),
}


class OptionsTest(unittest.TestCase):
    def test_every_option_of_npm_is_a_decision(self):
        """Cada una se explica, no cambia nada o se muestra: ninguna queda sin que alguien lo haya decidido."""
        for name in OF_NPM:
            with self.subTest(name=name):
                self.assertEqual(is_told("npm", name) + (name in HARMLESS["npm"]) + (name in SHOWN["npm"]), 1)

    def test_harmless_list_is_fixed(self):
        """Si esta prueba falla, alguien agregó una opción a las inofensivas: tiene que ser seguro que no cambia qué se
        descarga, de dónde, qué corre ni en quién se confía."""
        self.assertEqual({part: len(names) for part, names in HARMLESS.items()}, {"npm": 159, "pnpm": 109, "bun": 36})
        self.assertEqual({part: len(names) for part, names in HARMLESS_VALUES.items()}, {"npm": 2, "pnpm": 10, "bun": 0})
        for part, names in SHOWN.items():
            for name in names:
                with self.subTest(part=part, name=name):
                    self.assertFalse(is_told(part, name) or is_harmless(part, name, "x"))
        for part, told in TOLD.items():
            self.assertFalse(HARMLESS[part] & {*told, *HARMLESS_VALUES[part]}, part)
        for name in ("package", "yes", "call", "cache"):  # nunca van ahí
            self.assertIn(name, TOLD["npm"])

    def test_values_that_change_something(self):
        for part, name, good, bad in (
            ("pnpm", "verify-deps-before-run", "error", "install"), ("pnpm", "resolution-mode", "highest", "lowest-direct"),
            ("pnpm", "trust-policy", "no-downgrade", "off"), ("npm", "allow-file", "none", "all"),
            ("npm", "allow-directory", "none", "all"), ("pnpm", "block-exotic-subdeps", "true", "false"),
            ("pnpm", "prefer-frozen-lockfile", "true", "false"), ("pnpm", "strict-store-pkg-content-check", "true", "false"),
            ("pnpm", "verify-store-integrity", "true", "false"), ("pnpm", "ignore-pnpmfile", "true", "x"),
        ):
            self.assertEqual((is_harmless(part, name, good), is_harmless(part, name, bad), is_harmless(part, name, "?")), (True, False, False))

    def test_options_of_a_server(self):
        for last, wanted in (("_authToken", (False, True)), ("certfile", (True, False)), ("tokenHelper", (False, False)), ("x", (False, False))):
            name = f"//npm.example/:{last}"
            self.assertEqual((is_told("npm", name), is_harmless("npm", name, "")), wanted, last)

    def test_names_of_an_env(self):
        def names(text):
            return [(one[1], bool(one["code"])) for one in ENV_NAME.finditer(text)]

        for name in ("PATH", "SHELL", "NODE_OPTIONS", "NODE_PATH", "BUN_OPTIONS", "GIT_SSH_COMMAND", "DYLD_INSERT_LIBRARIES", "LD_PRELOAD"):
            self.assertEqual(names(f"{name}=x"), [(name, True)])
        for name in ("HOME", "TMPDIR", "TMP", "TEMP", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "BUN_INSTALL", "BUN_INSTALL_CACHE_DIR", "BUN_CONFIG_REGISTRY",
                     "BUN_TMPDIR", "BUN_UNA_NUEVA", "npm_config_registry", "NPM_CONFIG_CACHE", "pnpm_config_x", "NODE_EXTRA_CA_CERTS",
                     "NODE_TLS_REJECT_UNAUTHORIZED", "HTTPS_PROXY", "http_proxy", "ALL_PROXY", "NO_PROXY", "SSL_CERT_FILE", "GITHUB_API_URL", "npm_execpath"):
            for line in (f"{name}=x", f"  export {name} = x", f"{name}: x", f"A=1\n{name}=x # nada"):
                self.assertEqual(names(line), [(name, False)], line)
        ordinary = """
            NODE_ENV=production\nBUN_ENV=test\nBUN_PUBLIC_API_URL=https://x.example\nPORT=3000\nDATABASE_URL=postgres://u:p@h/x\nNPM_TOKEN=x
            GITHUB_TOKEN=x\nGITHUB_CLIENT_ID=x\nHOMEPAGE=x\nMY_HOME=x\nAWS_REGION=x\nNEXT_PUBLIC_PATH=/x\nLOG_PATH=x\n# HOME=x\nTEMPLATE=x\nAPP-HOME=x
        """
        self.assertEqual([name for name, _ in names(re.sub("(?m)^ +", "", ordinary))], [])


if __name__ == "__main__":
    unittest.main()
