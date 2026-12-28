"""Qué hace cada programa en un texto de la Terminal: qué descarga, qué ejecuta, y qué archivos nombra o guarda.

shell.py ya separó las órdenes, y flow.py sigue lo que pasa de una a otra. Un programa escrito en la misma orden se devuelve
entero, y lo mira programs.py.
"""
import os
import re
import sys
from functools import lru_cache
from posixpath import join, normpath
from typing import Callable, Dict, Iterable, List, NamedTuple, Optional, Sequence

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE]

from domains import TooMuchWork  # noqa: E402
from flow import (  # noqa: E402
    IN_SIGHT, IS_GIVEN, LETTER, LONG_VALUES, MAX_COMMAND, MAX_PATH, MAX_VALUE, MAX_WRAPPERS, NOTE, SCHEME, SOCKET,
    STDIN_FILES, STDOUT_FILES, VARIABLE, WRAPPERS, Call, Flow, Function, Has, Written, from_command, is_spelled, is_spelled_in,
    letter_of,
)
from folders import MAX_LEFT, Place  # noqa: E402
from shell import NOT_SEEN, ORDER, STDIN, Command, Source, Word, as_is  # noqa: E402

MAX_NAMES = 1000  # de `alias`
MAX_CALLS = 3000  # órdenes de npm: por cada una se busca un package.json
OBJECT = r"(?:globalThis|window|global|self)\s{0,9}"
CALL = r"\s{0,9}(?:\.\s{0,9}(?:get|post|put|patch|head|request|create|default|stream|all)\s{0,9})?\("
GETS = re.compile(  # cómo descarga algo un programa
    rf"(?:(?<![\w$.])(?<!function )|{OBJECT}\.\s{{0,9}})(?:\$?fetch|ofetch|nodeFetch|node_fetch|axios|got|ky|request|needle"
    rf"|superagent|undici){CALL}|\b(?:urlopen|urlretrieve|HTTPS?Connection|requests\s{{0,9}}\.\s{{0,9}}Session)\s{{0,9}}\("
    r"|\bhttps?\s{0,9}\.\s{0,9}(?:get|request)\s{0,9}\("
    r"|\brequire\s{0,9}\(\s{0,9}[\"'`](?:node:)?(?:https?|axios|node-fetch|got|request|undici)[\"'`]\s{0,9}\)\s{0,9}[.(]"
    r"|\bXMLHttpRequest\b|\.(?:getJSON|getScript|ajax)\s{0,9}\(|\b(?:requests|httpx|urllib2?|urllib3|undici)"
    r"\s{0,9}\.\s{0,9}(?:get|post|request|fetch)\s{0,9}\(|\bfile_get_contents\s{0,9}\(\s{0,9}[\"']https?:"
    r"|\basync\s{1,9}with\s{1,9}[\w.]{1,60}\.(?:get|post|put|request)\s{0,9}\("  # aiohttp
    r"|\bcurl_exec\s{0,9}\(|\bNet::HTTP\b|\bURI\.open\b|\b(?:DownloadString|HttpGet)\s{0,9}\(|\bLWP::\w")
LOADS = re.compile(r"\b(?:import|from)\b\s{0,9}\(?\s{0,9}[\"'`](?:https?:|data:)", re.I)  # import('https://…')
DECODES = re.compile(  # Buffer.from("…", "base64"), y no .toString("base64") ni .digest("hex")
    r"\batob\b|(?<!toString\()(?<!digest\()[\"'`](?:base64|hex)[\"'`]"
    r"|b(?:64|32|16)decode|decode_?(?:base)?64|fromhex|fromCharCode|(?<!struct\.)\bunpack")
IN_BASE64 = re.compile(r"data:[\w/+.=;-]{0,200};\s{0,9}base64,", re.I)  # un programa que no se lee
# El programa de una orden ejecuta lo que le pasan: exec(sys.stdin.read())
RUNS_TEXT = re.compile(  # /v(.*)/.exec(s) y re.compile("v(.*)") solo buscan
    r"\b(?:eval|Function|system|spawn\w{0,9}|[pP]open|child_process|runIn\w{1,20}|_compile)\b"
    r"|(?:(?<![\w$.])|\b(?:cp|builtins|__builtins__)\.)(?:exec|compile)\b")
READS_STDIN = re.compile(r"stdin|STDIN|\$<|ARGF|readFileSync\s{0,9}\(\s{0,9}0|<>|\binput\s{0,9}\(|\bgets\b")
IN_APPLESCRIPT = re.compile(r"do\s{1,9}shell\s{1,9}script\s{1,9}\"([^\"\\]*(?:\\.[^\"\\]*)*)\"", re.S)
ECHO_OPTION, PRINT_OPTION = re.compile("-[neE]{1,3}"), re.compile(r"-[A-Za-z]{0,9}|--")

SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "mksh", "ash", "rbash", "fish", "csh", "tcsh", "cmd", "powershell", "pwsh", "su"}
# Cada lenguaje, y las opciones que van antes de un programa escrito ahí mismo
LANGUAGES = {"python": "c", "pypy": "c", "node": "ep", "nodejs": "ep", "perl": "eE", "ruby": "e", "php": "r", "osascript": "e",
             "bun": "ep", "deno": "", "tsx": "ep", "ts-node": "ep", "lua": "e", "swift": "e"}
WITH_VALUE = {"python": "WX", "node": "rC", "ruby": "rI", "perl": "IM", "php": "dcz", "osascript": "ls"}
SUBCOMMANDS = {"deno": {"run", "serve", "test", "install", "x"}, "bun": {"run", "x"}}
RUN_TEXTS = {"trap", "watch", "parallel", "concurrently", "nodemon"}  # corren las órdenes que les dan como un texto
BUILDS = {"make", "gmake", "cargo", "go"}  # corren lo que hay en la carpeta
CURL, WGET = "AbcCdDeEFhHKmoPQrtTuUwxXyYz", "aeioOPtTQUwlADRIXBY"
POWERSHELL_VALUES = {"-executionpolicy", "-ep", "-ex", "-w", "-windowstyle", "-version", "-inputformat", "-outputformat"}
TURNS = re.compile(r"[-+]\d{1,9}")  # cd -2, popd +1
APART = re.compile(  # lo que corre en otra Terminal, aunque se llame igual
    r"(?:\A|/)(?:sudo|doas|env|nohup|nice|arch|xargs|caffeinate|setsid|stdbuf|g?timeout|script|busybox|ionice|unbuffer)\Z"
    r"|/(?:cd|pushd|popd|dirs)\Z")
DOWNLOADS = {"nc", "ncat", "netcat", "dig", "nslookup", "http", "https", "xh", "lynx", "w3m", "ftp", "tftp", "ssh"}
WEB_REQUESTS = {"iwr", "irm", "invoke-webrequest", "invoke-restmethod", "start-bitstransfer"}
IN_POWERSHELL = re.compile(r"Net\.WebClient|\.Download(?:String|File|Data)\b|\bInvoke-RestMethod\b|\bInvoke-WebRequest\b", re.I)
UNPACKS = {"gunzip", "zcat", "gzcat", "bunzip2", "bzcat", "unxz", "xzcat", "gzip", "bzip2", "xz", "zstd", "uudecode"}
ALWAYS_UNPACK = {"gunzip", "zcat", "gzcat", "bunzip2", "bzcat", "unxz", "xzcat", "uudecode"}
FILTERS = {"cat", "tee", "sed", "awk", "gawk", "grep", "egrep", "head", "tail", "tr", "tac", "sort", "uniq", "cut", "jq", "rev",
           "xargs", "perl", "envsubst", "dos2unix", "pv", "sponge", "nl", "fold", "paste"}
OPENS_FILE = {"open", "installer", "start", "java", "msiexec", "xdg-open", "launchctl"}
SHOWN = re.compile(r"\.(?:html?|pdf|png|jpe?g|gif|svg|csv|json|log|txt|md)\Z", re.I)  # abrir uno de estos no ejecuta nada
PACKAGE_RUNNERS = {"npx", "bunx", "pnpx", "uvx", "pipx"}
MANAGERS = {"npm", "pnpm", "yarn", "bun", "corepack"}
IN_FOLDER = ("--prefix", "--cwd", "--dir", "-C")  # npm --prefix a run b
OF_PACKAGE = ("--workspace", "--filter", "-w", "-F")  # npm run b -w a
OF_ALL = {"--workspaces", "-ws", "--recursive", "-r", "workspaces"}
OF_ROOT = {"--workspace-root", "-w"}  # de pnpm

ON_ANOTHER = re.compile(r"[\w.@-]{2,200}:(?!//)|\w{2,9}://")  # scp a@b:c .
SCHEDULE = re.compile(r"^\s{0,9}(?:@\w{1,20}|(?:[\d*/,-]{1,99}\s{1,9}){5})", re.M)  # de crontab
IN_AWK = re.compile(r"\bsystem\s{0,9}\(\s{0,9}\"([^\"\\]*(?:\\.[^\"\\]*)*)\"", re.S)
IN_WEB_CLIENT = re.compile(r"DownloadFile\s{0,9}\([^,()]{1,5000},\s{0,9}[\"']?([^\s\"')]{1,4000})")
ROTATED = re.compile(r"[b-zB-Z]-[zZ][aA]-")  # tr a-z n-za-m
IN_FORMAT = re.compile(r"%[sb]")
REMOTE = re.compile(  # un repositorio no: miles de proyectos corren así sus herramientas
    r"https?://(?!(?:www\.)?(?:github\.com|gitlab\.com|bitbucket\.org)/[\w.-]{1,99}/[\w.-]{1,99}/?(?:#|\Z))", re.I)
REMOTE_PACKAGE = re.compile(rf"(?:[\w./@\[\]-]{{1,200}}?\s{{0,9}}@\s{{0,9}})?{REMOTE.pattern}", re.I)  # npm i a@https://…
WHEEL = re.compile(r"\.whl(?:[?#]|\Z)", re.I)
INSTALLS = {"i", "in", "ins", "inst", "insta", "instal", "install", "isnt", "isnta", "isntal", "isntall", "add"}
# Opciones de pip que llevan una dirección o una carpeta, y no es la de un paquete
WITH_ADDRESS = {"-i", "--index-url", "--extra-index-url", "-f", "--find-links", "--proxy", "-r", "--requirement", "-c",
                "--constraint", "-t", "--target", "--prefix", "--root", "--cache-dir", "--log"}
OF_LIST = re.compile(r"(?:-r ?|--requirement[ =])(\S+)")  # pip install -r a.txt
ASKS = {"--version", "version", "-v", "-V", "--help", "-h"}  # solas, ningún programa mira la carpeta
MAKEFILES = ("Makefile", "GNUmakefile")
PROJECT = {"make": MAKEFILES, "gmake": MAKEFILES, "cargo": ("Cargo.toml",), "go": ("go.mod",),
           "pip": ("setup.py", "pyproject.toml")}  # lo que cada uno busca en la carpeta. Los demás, package.json
ADDRESS_NAME = re.compile(r"\w/([\w.%-]{1,200})(?=[\s\"'?#]|\Z)")
ARCHIVE = re.compile(r"\.(?:git|tar|t?gz|tbz2?|txz|zip|tar\.\w{1,4})\Z", re.I)

# Las opciones de npm que no llevan un valor, y las que sí, de su propio código: npm 12.2.3, @npmcli/config. Después de
# una que no conoce, la palabra que sigue también es de un paquete, pero otra versión puede conocerla
NPM_ALONE = set("""
    all allow-same-version allow-scripts-pending allow-scripts-pin allow-unused-patches audit bin-links browser bypass-2fa
    color commit-hooks dangerously-allow-all-scripts desc description dev diff-ignore-all-space diff-name-only diff-no-prefix
    diff-text dry-run engine-strict expect-results force foreground-scripts format-package-lock fund git-tag-version global
    global-style help if-present ignore-existing ignore-extension ignore-patch-failures ignore-scripts include-attestations
    include-staged include-workspace-root init-private install-links iwr json keep-edit-dir legacy-bundling legacy-peer-deps
    link local long no offline omit-lockfile-registry-resolved optional package-lock package-lock-only packages-all parseable
    porcelain prefer-dedupe prefer-offline prefer-online production progress provenance quiet read-only readonly
    rebuild-bundle save save-bundle save-dev save-exact save-optional save-peer save-prod sign-git-commit sign-git-tag silent
    strict-allow-scripts strict-npmrc strict-peer-deps strict-ssl timing unicode update-notifier usage verbose version
    versions workspaces workspaces-update ws yes
""".split())
NPM_VALUES = set("""
    _auth access allow-directory allow-file allow-git allow-remote allow-scripts also audit-level auth-type before ca cache
    cache-max cache-min cafile call cert cidr cpu depth diff diff-dst-prefix diff-src-prefix diff-unified edit-dir editor
    enjoy-by expect-result-count expires extension-file fetch-retries fetch-retry-factor fetch-retry-maxtimeout
    fetch-retry-mintimeout fetch-timeout git global-ignore-file globalconfig heading https-proxy include init-author-email
    init-author-name init-author-url init-license init-module init-type init-version init.author.email init.author.name
    init.author.url init.license init.module init.version install-strategy key libc local-address location lockfile-version
    loglevel logs-dir logs-max maxsockets message min-release-age min-release-age-exclude name node-gyp node-options noproxy
    omit only orgs orgs-permission os otp pack-destination package packages packages-and-scopes-permission password
    patches-dir prefix preid provenance-file proxy reg registry replace-registry-host save-prefix sbom-format sbom-type scope
    scopes script-shell searchexclude searchlimit searchopts searchstaleness shell tag tag-version-prefix to
    token-description umask user-agent userconfig viewer which workspace
""".split())
# De los demás solo estas, también de su código. Con otra no se sabe
VALUES = {"npm": NPM_VALUES, "pnpm": {"registry", "proxy", "https-proxy"}, "yarn": {"registry", "proxy", "https-proxy"}}
VALUE_LETTERS = {"npm": "CLcmw", "pnpm": "CF"}


class Options(NamedTuple):
    values: Dict[str, List[Word]]  # cada opción, y lo que se le da
    operands: List[Word]  # lo demás

    def of(self, *names: str) -> List[Word]:
        return [word for name in names for word in self.values.get(name, ())]

    def has(self, *names: str) -> bool:
        return any(name in self.values for name in names)


def _options(words: Sequence[Word], valued: str) -> Options:
    values: Dict[str, List[Word]] = {}
    operands: List[Word] = []
    rest = iter(words)
    for word in rest:
        text = word.text
        if text == "--":
            operands += rest
        elif text.startswith("--"):
            name, sign, value = text.partition("=")
            given = word.after(len(name) + 1) if sign else next(rest, None) if name in LONG_VALUES else None
            values.setdefault(name, []).extend([given] if given else [])
        elif text[:1] == "-" and len(text) > 1:
            for number, letter in enumerate(text[1:], 2):
                known = values.setdefault("-" + letter, [])
                if letter in valued:
                    given = word.after(number) if text[number:] else next(rest, None)
                    known.extend([given] if given else [])
                    break
        else:
            operands.append(word)
    return Options(values, operands)


class Commands(Flow):
    """Las órdenes de un texto, y lo que hace cada una."""
    runners = 0  # programas que corren otro, uno dentro de otro

    def _do(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        """Lo que hace una orden, y lo que da."""
        command.program, command.is_known = "", True
        words, name, token = self._unwrapped(command, words)
        if not words:
            return command.source
        command.program = name
        is_downloaded = self._is_downloaded(words[0])  # antes de mirar lo que corre: puede tener un «npm»
        if self.saved and self.saved.get(self._at(self._expand(words[0].text)), STDIN).kind == "saved":
            self.runs_saved = True
        # Puede llamarse como un programa, y no siempre se sabe cuál de los dos corre
        called = self._call(command, self.functions[name], words[1:], fed) if name in self.functions else None
        self.where.call(name)
        source = self._known(command, words, name, token, fed)
        if is_downloaded and command.is_known:
            self.doubts.append(command.start)
        return self._together((called, source)) if called else source

    def _known(self, command: Command, words: List[Word], name: str, token: str, fed: Optional[Source]) -> Optional[Source]:
        """Lo que hace un programa conocido. De los demás, lo que se puede suponer."""
        rest = words[1:]
        if name in SHELLS:
            return self._shell(command, name, rest, fed, token)
        if name in LANGUAGES and not (name == "bun" and rest and rest[0].text in INSTALLS):
            return self._language(command, name, rest, fed)
        if name in ("eval", "iex", "invoke-expression"):
            return self._eval(command, rest, fed)
        if name in ("source", "."):
            given = self._run_script(command, rest[0], fed) if rest else self._run(command, fed)
            self.where.is_lost = True  # puede tener un «cd»
            return given
        found = getattr(self, "_do_" + name.replace("-", "_"), None) if name.isascii() else None
        if found:
            return found(command, rest, fed)
        if name in DOWNLOADS or name in WEB_REQUESTS or IN_POWERSHELL.search(command.text) and any(
                IN_POWERSHELL.search(word.text) for word in words):
            return self._download(command, name, rest)
        if name in UNPACKS:
            return self._unpack(command, name, rest, fed)
        if name in PACKAGE_RUNNERS:
            return self._package(command, rest, fed)
        if name in MANAGERS:
            return self._manager(command, name, rest, fed)
        if name in RUN_TEXTS:
            for word in rest:
                if " " in word.text:
                    self._nested(command, word, None)
            return None
        if name in BUILDS:
            self._run_folder(command, name, rest)
            return None
        if name in OPENS_FILE:
            for word in rest:
                path = self._at(self._expand(word.text))
                if not SHOWN.search(path) and (path not in self.folders or path.endswith(".app")):
                    self._run_file(command, word, fed)
            return None
        if name in self.functions:
            return None
        for number, word in enumerate(rest):  # docker run a sh -c "…"
            options = [one.text for one in rest[number + 1:number + 3]]
            if self._name(word) in SHELLS and any(one[:1] == "-" and "c" in one for one in options):
                return self._shell(command, self._name(word), rest[number + 1:], fed, "")
        if words[-1].text != "]]":  # [[ -n "$A" && "$A" != b ]]
            command.is_known = False
            self._run_first(command, words[0], fed)
        if name in FILTERS:
            return self._filter(rest, fed)
        return None

    # --- Lo que se ejecuta ---

    def _shell(self, command: Command, name: str, words: List[Word], fed: Optional[Source], token: str) -> Optional[Source]:
        if name in ("cmd", "powershell", "pwsh"):
            return self._windows_shell(command, words, fed)
        given = _options(words, "oOc" if name == "su" else "oO")
        operands = given.of("-c") if name == "su" else given.operands
        if given.has("-c"):
            if token and (not operands or operands[0].text.strip().startswith(token)):  # xargs -I% sh -c %
                self._run(command, fed)
            elif operands:
                return self._nested(command, operands[0], fed)
            return None
        if any(SOCKET.match(word.text) for word in (*command.saves, *command.reads)):  # bash -i >& /dev/tcp/…
            self._danger(from_command(command, "hidden"))  # corre lo que escriba quien está del otro lado
        elif name != "su":
            is_fed = given.has("-s") or not operands
            return self._run(command, fed) if is_fed else self._run_script(command, operands[0], fed)
        return None

    def _windows_shell(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        at = 0
        while at < len(words) and words[at].text[:1] in ("-", "/"):
            option = words[at].text.casefold()
            at += 1
            if option in ("-c", "-command", "/c", "/k"):
                break
            if option in ("-e", "-ec", "-enc", "-encodedcommand") and at < len(words):  # un programa en base64
                self._danger(from_command(command, "hidden"))
                return None
            if option in ("-f", "-file") and at < len(words):
                self._run_script(command, words[at], fed)
                return None
            at += option in POWERSHELL_VALUES
        if at == len(words) or words[at].text == "-":
            self._run(command, fed)
            return None
        return self._nested(command, self._joined(words[at:]), fed)

    def _eval(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        if not words:
            self._run(command, fed)
            return None
        for word in words:
            source = self._whole(word)
            if source and source.kind != "written" or word.inner and IN_POWERSHELL.search(word.text):
                self._run(command, source or from_command(command))
                return None
        return self._nested(command, self._joined(words), fed, True)

    def _language(self, command: Command, name: str, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        """Un programa de otro lenguaje: escrito en la orden, en un archivo, o lo que reciba."""
        letters, valued = LANGUAGES[name], WITH_VALUE.get(name, "")
        codes: List[Word] = []
        rest = iter(words)
        for word in rest:
            text = word.text
            option, sign, value = text.partition("=")
            if option in ("--eval", "--print") or name == "deno" and text == "eval":
                codes += [word.after(len(option) + 1)] if sign else [one for one in [next(rest, None)] if one]
            elif option in ("--import", "--require", "--loader", "--experimental-loader"):
                self._load(command, word.after(len(option) + 1) if sign else next(rest, None), name, codes)
            elif text[:1] == "-" and len(text) > 1:
                at = next((number for number, letter in enumerate(text) if letter in letters + valued + "m"), 0)
                if text[:2] == "--" or not at:
                    continue
                if text[at] in letters:
                    more = text[at + 1:]
                    one = next(rest, None) if not more or more.isalnum() and len(more) < 4 else word.after(at + 1)
                    codes += [one] if one else []
                elif text[at] == "m" and name in ("python", "pypy"):  # python -m modulo
                    is_pip = text[at + 1:] == "pip" or at == len(text) - 1 and getattr(next(rest, None), "text", "") == "pip"
                    return self._do_pip(command, list(rest), fed) if is_pip else None
                elif text[at] in valued and at == len(text) - 1:
                    loaded = next(rest, None)
                    if name == "node" and text[at] == "r":
                        self._load(command, loaded, name, codes)
            elif text not in SUBCOMMANDS.get(name, ()):
                if name == "deno" and REMOTE.match(text):
                    self._danger(from_command(command))
                elif not codes:
                    self._run_script(command, word, fed, name)
                break
        else:
            if not codes:
                self._run(command, fed, name)
        for word in codes:
            self._code(command, name, word, fed)
        if any(DECODES.search(word.text) or is_spelled(word.text) for word in codes):
            return from_command(command, "hidden")
        return from_command(command) if any(GETS.search(word.text) for word in codes) else None

    def _load(self, command: Command, word: Optional[Word], language: str, codes: List[Word]) -> None:
        """Lo que se carga antes que el programa: node --import a."""
        if word and word.text.startswith("data:"):
            codes.append(word)
        elif word and REMOTE.match(word.text):
            self._danger(from_command(command))
        elif word:
            self._run_script(command, word, None, language)

    def _code(self, command: Command, language: str, word: Word, fed: Optional[Source]) -> None:
        """Un programa escrito en la orden."""
        source = self._whole(word)
        if source and source.kind != "written":
            self._run(command, source, language)
            return
        self.programs.append(Written(word.start, language, self._said(word)))
        if IN_BASE64.match(word.text):
            self._danger(from_command(command, "hidden"))
        for found in LOADS.finditer(word.text):
            self._danger(Source("hidden" if "data:" in found[0].lower() else "download", word.start, word.text))
        if fed and RUNS_TEXT.search(word.text) and READS_STDIN.search(word.text):
            self._run(command, fed, language)
        for found in IN_APPLESCRIPT.finditer(word.text):
            self._nested(command, Word(re.sub(r"\\(.)", r"\1", found[1]), word.start), None)

    @staticmethod
    def _first_told(words: Iterable[Word], language: str) -> str:
        """De «"$@"», el archivo que corre: lo primero que no es una opción. Con el programa escrito ahí, ninguno."""
        valued = WITH_VALUE.get(language, "" if language else "oO")
        rest = iter(words)
        for word in rest:
            text = word.text
            if text[:1] != "-":
                return text
            known = next((one for one in text[1:] if one in valued + LANGUAGES.get(language, "") + "cm"), "")
            if text in ("--eval", "--print") or text[:2] != "--" and known and known not in valued:
                break
            if text in LONG_VALUES or text[:2] != "--" and known and text[-1] == known:
                next(rest, None)
        return ""

    def _call(self, command: Command, called: Function, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        """Una función del mismo texto."""
        if called.takes:
            self._run(command, fed)
        told = {str(number): word.text for number, word in enumerate(words, 1)}
        firsts: Dict[str, str] = {}
        for language in {one.language for one in called.given}:
            self.work(sum(len(word.text) for word in words))
            firsts[language] = self._first_told(words, language)
        for one in called.given:
            told["@"] = told["*"] = firsts[one.language]
            size = sum(len(told.get(found[1] or found[2], "")) for found in IS_GIVEN.finditer(one.path))
            self.work(ORDER + len(one.path) + size)
            path = IS_GIVEN.sub(lambda found: told.get(found[1] or found[2], found[0]), one.path)
            if not path:
                continue
            if one.source:
                self._save(path, one.source, one.path in self.folders)
            else:
                self._run_script(command, Word(path, command.start), None, one.language)
        source = called.source
        if source and any(one.kind == "stdin" for one in (source, *source.more)):  # f() { cat; }
            source = self._together((source, fed))
        if source and source.kind in NOT_SEEN:
            is_hidden = any(map(self._is_hidden, words))  # a "$(echo … | base64 -d)"
            if any(self._is_hidden(word, "stdin") for word in words) and not IN_SIGHT.search(self._expand(source.text)):
                self.told.add(command.start)
            both = f"{command.text[:MAX_COMMAND]}\n{source.text[:MAX_COMMAND]}"
            self.work(len(both))
            first, *more = [one._replace(
                place=command.start, more=(), kind="hidden" if is_hidden and not IN_SIGHT.search(one.text) else one.kind)
                for one in (source, *source.more)]
            return first._replace(text=both, more=tuple(more))
        return source

    # --- Lo que se descarga ---

    def _is_hidden(self, word: Word, kind: str = "file") -> bool:
        """Si la dirección se descifra, o si el servidor sale de un archivo del repositorio. Es normal que esté en una variable,
        en lo que recibe una función o en lo que da otra orden. Con «stdin», si sale de lo que se está leyendo."""
        text = self._expand(word.text)
        if IN_SIGHT.match(text):
            return False
        inner = [one.source for one in word.inner if one.kind != ">("]
        named = [self.names.get(found[1] or found[2]) for found in VARIABLE.finditer(text)]
        start = SCHEME.sub("", text, count=1)
        first = named if VARIABLE.match(start) else inner if start[:1] in ("$", "`") else []
        return any(one and one.kind in ("hidden", "packed") for one in (*inner, *named)) or any(
            one and one.kind == kind for one in first[:1])

    def _get(self, command: Command, addresses: Sequence[Word], lists: Sequence[Optional[Source]] = ()) -> Source:
        """Lo que se descarga de esas direcciones. `lists` es de dónde salen las demás."""
        if any(self._is_hidden(word, "stdin") for word in addresses):
            self.told.add(command.start)
        is_seen = any(IN_SIGHT.match(self._expand(word.text)) for word in addresses)
        is_hidden = is_spelled_in(command) or any(map(self._is_hidden, addresses)) or not is_seen and any(
            one and one.kind in ("hidden", "packed", "file") for one in lists)
        return from_command(command, "hidden" if is_hidden else "download")

    def _read_from(self, word: Word, fed: Optional[Source]) -> Optional[Source]:
        """Lo que hay en un archivo, o lo que recibe la orden si es «-»."""
        if word.text in STDIN_FILES:
            return fed
        source, path = self._found(word.text) or self._file(word), self._at(self._expand(word.text))
        if source and source.kind == "file" and self._came_from(path) and not (self.has and self.has(path)):
            return Source("moved", word.start, path)
        return source

    def _do_curl(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        given = _options(words, CURL)
        if not given.operands and not given.has("--url", "-K", "--config") and not self._is_by_xargs(command):
            return None
        lists = [self._read_from(word, fed) for word in given.of("-K", "--config")]
        source = self._get(command, given.operands + given.of("--url"), lists + [fed] * self._is_by_xargs(command))
        files = [word.text for word in given.of("-o", "--output")]
        if given.has("-O", "--remote-name", "--remote-name-all"):
            files += self._names_of(given.operands + given.of("--url"))
        folder = given.of("--output-dir")
        for file in files:
            self._save(join(folder[0].text, file) if folder else file, source)
        return None if files and STDOUT_FILES.isdisjoint(files) else source

    @staticmethod
    def _is_by_xargs(command: Command) -> bool:
        """Si la dirección se la da otra orden."""
        return any(word.text == "xargs" for word in command.words)

    def _do_wget(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        given = _options(words, WGET)
        if not given.operands and not given.has("-i") and not self._is_by_xargs(command):
            return None
        lists = [self._read_from(word, fed) for word in given.of("-i", "--input-file")]
        source = self._get(command, given.operands, lists + [fed] * self._is_by_xargs(command))
        files = [word.text for word in given.of("-O", "--output-document")] or self._names_of(given.operands)
        folder = given.of("-P", "--directory-prefix")
        for file in files:
            self._save(join(folder[0].text, file) if folder else file, source)
        return source

    def _do_aria2c(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        given = _options(words, "odxi")
        source = self._get(command, given.operands, [self._read_from(word, fed) for word in given.of("-i", "--input-file")])
        folder = given.of("-d", "--dir")
        for file in [word.text for word in given.of("-o", "--out")] or self._names_of(given.operands):
            self._save(join(folder[0].text, file) if folder else file, source)
        return None

    def _names_of(self, addresses: List[Word]) -> List[str]:
        """Con qué nombre queda lo que se descarga de cada una."""
        return [name for word in addresses for name in ADDRESS_NAME.findall(self._expand(word.text))[-1:]]

    def _download(self, command: Command, name: str, words: List[Word]) -> Optional[Source]:
        if not words and name in DOWNLOADS:
            return None
        source = self._get(command, words)
        if name in ("nc", "ncat", "netcat") and any(re.match(r"-\w{0,9}[ec]|--(?:sh-)?exec", word.text) for word in words):
            self._danger(source._replace(kind="hidden"))  # nc servidor 443 -e /bin/sh
        for number, word in enumerate(words[:-1]):
            if word.text.casefold() in ("-outfile", "-o", "-out", "-destination"):
                self._save(words[number + 1].text, source)
        for found in IN_WEB_CLIENT.finditer(command.text):
            self._save(found[1], source)
        return source

    def _do_git(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        given = _options(words, "bcCouj")
        for word in given.of("-c"):  # git -c alias.a='!sh …' a
            name, _, value = word.text.partition("=")
            if value[:1] == "!":
                self._nested(command, word.after(len(name) + 2), fed)
        if [word.text for word in given.operands[:1]] == ["clone"] and len(given.operands) > 1:
            names = [word.text.rstrip("/")[-300:] for word in given.operands[1:3]]
            name = names[1] if len(names) > 1 else ARCHIVE.sub("", names[0]).rpartition("/")[2]
            self._save(name, self._get(command, given.operands[1:2]), True)
        return None

    def _package(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        """npx y los suyos. Con un repositorio es normal, y solo se mira el paquete: lo demás es para él."""
        given = _options(words, "pc")
        operands = given.operands[1:] if [word.text for word in given.operands[:1]] == ["run"] else given.operands
        if any(REMOTE.match(word.text) for word in (*operands[:1], *given.of("-p", "--package", "--from"))):
            self._danger(from_command(command))
        for word in given.of("-c", "--call"):
            self._nested(command, word, fed)
        name = self._name(operands[0]) if operands else ""
        if name not in WRAPPERS and name not in RUN_TEXTS and name not in LANGUAGES:
            return None
        self.runners += 1
        if self.runners > MAX_WRAPPERS:  # npx env npx env …
            raise TooMuchWork
        source = self._do(command, operands if name in LANGUAGES else list(words[words.index(operands[0]):]), fed)
        self.runners -= 1
        return source

    def _manager(self, command: Command, name: str, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        texts = {word.text for word in words}
        given = _options(words, VALUE_LETTERS.get(name, "Cw"))
        operands = [word.text for word in given.operands]
        if name == "npm" and operands[:1] in (["view"], ["info"], ["show"], ["v"]):
            return from_command(command)
        self._run_folder(command, name, words)
        if any(one in INSTALLS for one in operands[:2]):
            self._install(command, name, words)
        if operands[:1] in (["exec"], ["x"], ["dlx"]):
            return self._package(command, words[words.index(given.operands[0]) + 1:], fed)
        packages = [self._expand(word.text)[:MAX_VALUE] for word in given.of(*OF_PACKAGE)]
        if operands[:1] == ["workspace"]:
            packages += operands[1:2]
        packages += ["*"] if texts & OF_ALL else ["/"] if name == "pnpm" and texts & OF_ROOT else []
        folders = self._all_at(next((self._expand(word.text) for word in given.of(*IN_FOLDER)), "."))
        if len(self.calls) > MAX_CALLS:
            raise TooMuchWork
        for package in packages or [""]:
            for folder in folders:
                folder = "" if folder == "." else folder[:MAX_VALUE]
                self.calls[Call(folder, package, tuple(self._expand(one) for one in operands))] = None
        return None

    def _install(self, command: Command, name: str, words: List[Word]) -> None:
        """npm i https://…: corre lo que trae ese paquete. Después de una opción, la dirección puede ser de ella."""
        for before, word in zip([None, *words], words):
            if not REMOTE_PACKAGE.match(word.text):
                continue
            option = before.text if before and before.text[:1] == "-" and "=" not in before.text else ""
            is_long = option[:2] == "--"
            if not option.strip("-") or not is_long and option[-1] not in VALUE_LETTERS.get(name, "Cw") or name == "npm" and (
                    option[2:] in NPM_ALONE or option[:5] == "--no-"):
                self._danger(from_command(command))
            elif is_long and option[2:] not in VALUES.get(name, ()):
                self.doubts.append(command.start)

    def _run_folder(self, command: Command, name: str, words: List[Word]) -> None:
        """Lo que corre según lo que haya en la carpeta: git clone a && cd a && npm i"""
        texts = [word.text for word in words]
        is_from_far = texts[:1] == ["install"] and (name == "go" and any("@" in one for one in texts) or  # go install x@latest
                                                    name == "cargo" and not any(one[:6] == "--path" for one in texts))
        if is_from_far or texts and ASKS.issuperset(texts) or name == "go" and texts[:1] == ["env"]:
            return
        found = self._found(".")
        self._run(command, found)
        names = PROJECT.get(name, ("package.json",))
        files = [path for one in names for path in self._all_at(one)]
        if not found and self.opened and self.has and not any(map(self.has, files)):
            self.work(sum(NOTE + len(one) for one in texts))
            named = (self._at(join(one.partition("[")[0], file)) for one in texts for file in names)
            if any(map(self.has, named)):  # make -C docs: quizás es la del proyecto
                self.doubts.append(command.start)
            else:
                self._run_opened(command, files[0])

    def _do_pip(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        """Con una dirección corre el setup.py de ese paquete. Uno ya armado, «.whl», no corre nada. El de una carpeta, si se
        dice cuál."""
        texts = [word.text for word in words]
        packages = [text for before, text in zip(["", *texts], texts) if before not in WITH_ADDRESS]
        if any(("://" not in one or "file:" in one) and not WHEEL.search(one) and (
                before in ("-e", "--editable") or one.startswith((".", "--editable=")) or one[:2] == "-e" != one
                or "/" in one and one[0] != "-")
               for before, one in zip(["", *packages], packages)):
            self._run_folder(command, "pip", words)
        for found in filter(None, map(OF_LIST.fullmatch, (*texts, *map(" ".join, zip(texts, texts[1:]))))):
            path = self._at(self._expand(found[1]))
            source = self._found(found[1]) or self._opened_from(path) if self.has and not self.has(path) else None
            if source and source.kind in NOT_SEEN:
                self.doubts.append(command.start)
        if "install" in texts and any(REMOTE_PACKAGE.match(one) and not WHEEL.search(one) for one in packages):
            self._danger(from_command(command))
        return None

    _do_pip3 = _do_pip

    def _do_scp(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        operands = _options(words, "cDFiJloPSXeBT").operands
        if not any(ON_ANOTHER.match(word.text) for word in operands[:-1]):
            return self._do_mv(command, words, fed)
        source = self._get(command, operands[:-1])
        for word in operands[:-1]:
            self._save(operands[-1].text, source, True)
            self._save(join(operands[-1].text, word.text.rpartition(":")[2].rpartition("/")[2]), source)
        return None

    _do_rsync = _do_scp

    def _do_aws(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        """aws s3 cp s3://a/b -"""
        given = _options(words, "").operands
        operands = [word.text for word in given]
        at = operands.index("s3") if "s3" in operands else len(operands)
        if operands[at + 1:at + 2] not in (["cp"], ["sync"], ["mv"]) or len(operands) < at + 3:
            return None
        address, place = operands[at + 2], operands[at + 3:at + 4]
        source = self._get(command, given[at + 2:at + 3])
        if not address.startswith("s3://") or place in ([], ["-"]):
            return source if place else None
        self._save(place[0], source, True)
        self._save(join(place[0], address.rpartition("/")[2]), source)
        return None

    def _do_gh(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        operands = _options(words, "RqtHfFXb").operands
        texts = [word.text for word in operands[:2]]
        if texts == ["repo", "clone"]:
            return self._do_git(command, operands[1:], fed)
        return self._get(command, operands[1:]) if texts == ["gist", "view"] or texts[:1] == ["api"] else None

    # --- Lo que estaba escondido, o escrito ahí ---

    def _do_base64(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        given = _options(words, "iobw")
        if not given.has("-d", "-D", "--decode"):
            return None
        source = from_command(command, "hidden")
        files = given.of("-o", "--output")
        for word in files:
            self._save(word.text, source)
        return None if files else source

    _do_base32 = _do_gbase64 = _do_base64

    def _do_xxd(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        given = _options(words, "cglos")
        source = from_command(command, "hidden") if given.has("-r") else None
        if source and len(given.operands) > 1:
            self._save(given.operands[1].text, source)
        return source

    def _do_openssl(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        texts = [word.text for word in words]
        if "s_client" in texts:
            return from_command(command)
        if "-d" not in texts:
            return None
        source = from_command(command, "hidden")
        if "-out" in texts[:-1]:
            self._save(texts[texts.index("-out") + 1], source)
            return None
        return source

    def _do_echo(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        texts, end = [], "" if command.program == "printf" else "\n"
        for word in words:
            source = self._whole(word)
            if source and source.kind != "written":
                return source
            if texts or not (ECHO_OPTION if command.program == "echo" else PRINT_OPTION).fullmatch(word.text):
                texts.append(source.text if source else self._said(word))
                self.work(len(texts[-1]))
            elif "n" in word.text:
                end = ""
        text = " ".join(texts)
        plain = LETTER.sub(letter_of, text).replace("\\n", "\n") + end
        return Source("hidden" if is_spelled(text) else "written", command.start, plain)

    _do_print = _do_write_output = _do_echo

    def _do_printf(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        """printf 'cu%s' rl"""
        if len(words) > 2 and words[0].text == "-v":  # queda en una variable
            source = self._do_printf(command, words[2:], fed)
            is_written = bool(source) and source.kind == "written"
            self._name_it(words[1].text, None if is_written else source, source.text if is_written else "")
            return None
        parts = IN_FORMAT.split(words[0].text) if words else []
        given = [word for word in words[1:] if word.text != "--"]
        if len(parts) > 1 and given and not any(word.inner for word in words):
            texts: List[str] = []  # con más palabras que lugares, el formato vuelve a empezar
            for start in range(0, len(given), len(parts) - 1):
                some = [self._said(word) for word in given[start:start + len(parts) - 1]]
                self.work(sum(map(len, parts)))
                texts += [*(part + text for part, text in zip(parts, some)), parts[-1]]
            words = [as_is("".join(texts), words[0].start)]
        return self._do_echo(command, words, fed)

    def _do_alias(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        for word in words:
            name, _, value = word.text.partition("=")
            if len(value) > MAX_VALUE or len(self.aliases) == MAX_NAMES:
                raise TooMuchWork
            self.aliases[name] = value
        return None

    def _do_awk(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        for word in words:
            for found in IN_AWK.finditer(word.text):
                self._nested(command, Word(re.sub(r"\\(.)", r"\1", found[1]), word.start), None)
        return self._filter(words, fed)

    _do_gawk = _do_awk

    def _do_tr(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        if fed and fed.kind in ("written", "file") and words and ROTATED.search(words[-1].text):
            return from_command(command, "hidden")
        return self._filter(words, fed)

    def _do_crontab(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        files = _options(words, "u").operands
        source = self._found(files[0].text) if files and files[0].text != "-" else fed
        if source and source.kind == "written":
            source = source._replace(text=SCHEDULE.sub("", source.text))
        self._run(command, source)
        return None

    def _do_cat(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        files = [word for word in words if word.text[:1] != "-" or word.text == "-"]
        return self._together(
            self._whole(word) or self._read_from(word, fed) for word in files) if files else fed

    def _filter(self, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        """Lo que da un programa que solo cambia lo que recibe, o lo que hay en un archivo."""
        files = [word for word in words if word.text[:1] not in "-+" and not word.text.isdigit()]
        if fed and fed.kind != "stdin" or not files:
            return fed
        # De «sed s/a/b/» no se sabe si es un archivo, y dentro de una función puede leer lo que le den
        return self._together((self._found(files[-1].text) or self._file(files[-1]), fed))

    def _do_rev(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        return from_command(command, "hidden") if fed and fed.kind in ("written", "file") else fed

    def _do_tee(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        for word in words:
            if word.text[:1] != "-" and not word.inner:
                self._save(word.text, fed)
        return fed

    def _do_dd(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        for word in words:
            if word.text.startswith("of="):
                self._save(word.text[3:], fed)
        return fed

    def _do_read(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        lines = self._lines(fed)
        values = [(one, "") for one in (fed, *lines)]
        for word in _options(words, "adinNptu").operands:
            self._name_it(word.text, fed, "")
            if lines:
                self.choices[word.text] = values
        return None

    _do_mapfile = _do_readarray = _do_read

    # --- Los archivos ---

    def _go(self, command: Command, change: Callable[[Place], Iterable[Place]], text: str = "..") -> None:
        """La cambia. `text` es a dónde va: una de adentro puede no existir, y con «..» siempre se puede."""
        can_fail = None if text.rstrip("/") == ".." else text[:2] != ".." and text[:1] not in ("/", "~") and "$" not in text
        # «sudo popd» y /usr/bin/cd son otro programa, y no cambian la de esta Terminal
        self.where.go(change, can_fail, not any(APART.search(word.text) for word in command.words))
        if any(len(one.folder) > MAX_PATH or len(one.left) > MAX_LEFT for one in self.where.now):
            raise TooMuchWork

    def _inside(self, place: Place, text: str) -> str:
        folder = normpath(text if text[:1] in ("/", "$", "~", "%", "`") else join(place.folder, text))
        self.work(len(folder))
        return "" if folder == "." else folder

    def _do_cd(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        operands = [self._expand(word.text) for word in words if not re.fullmatch("-[a-zA-Z-]+", word.text)] or ["~"]
        if operands[0] in ("-", "$OLDPWD", "${OLDPWD}"):
            self._go(command, lambda one: [one._replace(folder=one.before, before=one.folder)])
        elif TURNS.fullmatch(operands[0]):  # cd -2: una de las que dejó un `pushd`
            self._go(command, lambda one: [one._replace(folder=text, before=one.folder) for text in (*one.left, one.folder)])
        else:
            self._go(command, lambda one: [
                one._replace(folder=self._inside(one, operands[0]), before=one.folder)], operands[0])
        return None

    def _do_pushd(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        operands = [self._expand(word.text) for word in words]
        if not operands:  # cambia por la de antes
            self._go(command, lambda one: [
                one._replace(folder=one.left[-1], left=(*one.left[:-1], one.folder)) if one.left else one])
        elif any(map(TURNS.fullmatch, operands)) or "-n" in operands:
            self._go(command, lambda one: [one._replace(folder=folder, left=(*one.left, one.folder)) for folder in (
                one.folder, *one.left, *(self._inside(one, text) for text in operands))])
        else:
            self._go(command, lambda one: [
                Place(self._inside(one, operands[-1]), (*one.left, one.folder), one.folder, one.is_sure)], operands[-1])
        return None

    def _do_popd(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        self.where.is_odd = self.where.is_odd or not any(one.left for one in self.where.now)

        def leave(one: Place) -> List[Place]:
            left = one._replace(folder=one.left[-1], left=one.left[:-1], before=one.folder) if one.left else one
            return [one._replace(left=one.left[:-1]), left] if words else [left]  # con «-n» o «+1» puede quedarse
        self._go(command, leave)
        return None

    def _do_dirs(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        if any(word.text[:1] == "-" and "c" in word.text for word in words):
            self._go(command, lambda one: [one._replace(left=())])
        return None

    def _do_exit(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        if command.program not in self.functions:
            self.where.stop(command.program == "exit")
        return None

    _do_return = _do_break = _do_continue = _do_exit

    def _do_mv(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        operands = _options(words, "mgot").operands
        for word in operands[:-1]:
            source = self._read_from(word, fed)
            name = self._expand(word.text).rstrip("/").rpartition("/")[2]
            self._save(operands[-1].text, source)
            self._save(join(operands[-1].text, name), source)
        return None

    _do_cp = _do_ln = _do_install = _do_ditto = _do_mv

    def _do_tar(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        words = [Word("-" + words[0].text, words[0].start), *words[1:]] if words and words[0].text[:1] != "-" else words
        given = _options(words, "fCTXbHIKLN")
        archive = given.of("-f", "--file")
        source = fed if not archive or archive[0].text == "-" else self._found(archive[0].text)
        if given.has("-x", "--extract", "--get") and source and source.kind in ("download", "hidden"):
            if given.has("-O", "--to-stdout"):
                return source
            self._extracted(source, archive, given.of("-C", "--directory"), given.operands)
        return None

    _do_bsdtar = _do_gtar = _do_tar

    def _do_unzip(self, command: Command, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        given = _options(words, "dxP")
        source = self._found(given.operands[0].text) if given.operands else None
        if source and given.has("-p"):
            return source
        if source and source.kind in ("download", "hidden"):
            self._extracted(source, given.operands[:1], given.of("-d"), given.operands[1:])
        return None

    def _extracted(self, source: Source, archive: List[Word], folder: List[Word], members: List[Word]) -> None:
        """Lo que sale de un archivo comprimido. Sin una carpeta, la que se llama como él."""
        where = folder[0].text if folder else ""
        if where:
            self._save(where, source, True)
        else:
            self.opened[self._at(".")] = source
            self.since.clear()
        names = [word.text for word in archive if word.text != "-"] or self._names_of([Word(source.text, 0)])
        for name in names:
            self._save(join(where, ARCHIVE.sub("", ARCHIVE.sub("", name.rpartition("/")[2]))), source, True)
        for word in members:
            self._save(join(where, word.text), source)

    def _unpack(self, command: Command, name: str, words: List[Word], fed: Optional[Source]) -> Optional[Source]:
        given = _options(words, "So")
        if name not in ALWAYS_UNPACK and not given.has("-d", "--decompress"):
            return None
        if not given.operands:
            return from_command(command, "packed") if fed and fed.kind in ("written", "file") else fed
        for word in given.operands:
            source = self._found(word.text)
            self._save(word.text.rpartition(".")[0], source)
            if source:
                return source
        return from_command(command, "packed")


@lru_cache(maxsize=2)  # las de un archivo se piden dos veces: por lo que hacen, y por los archivos que nombran
def commands_in(text: str, path: str = "", has: Optional[Has] = None) -> Commands:
    """Las órdenes de un script, según cómo se llama: los de Windows no pasan un texto de una línea a otra."""
    kind = path.lower().rpartition(".")[2]
    return Commands(text, {"ps1": "ps1", "bat": "bat", "cmd": "bat"}.get(kind, ""), has=has)
