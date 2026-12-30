"""Pruebas de src/repos/domains.py, que busca dominios en el texto de un atacante, de sus listas y de tools/update-domains.py,
que las escribe. Sin red: `download` es simulado."""
import contextlib
import importlib.util
import io
import itertools
import json
import random
import re
import sys
import tempfile
import time
import tracemalloc
import unicodedata
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src/repos"))

import domains  # noqa: E402
import lists_store  # noqa: E402
from domains import Place, TooMuchWork, addresses_in, is_shared, kind_of, known_names, rdap_server, registrable  # noqa: E402

spec = importlib.util.spec_from_file_location("update_domains", ROOT / "tools/update-domains.py")
update_domains = importlib.util.module_from_spec(spec)
spec.loader.exec_module(update_domains)
DATA = ROOT / "src/repos/data"

TAKEN = {
    'fetch("https://api.sitio-raro.com/x")': ["api.sitio-raro.com"],
    'const u = "https:\\/\\/a.sitio-raro.com"': ["a.sitio-raro.com"],
    "u=https%3A%2F%2Fb.sitio-raro.com": ["b.sitio-raro.com"],
    '"//cdn.sitio-raro.com/a.js"': ["cdn.sitio-raro.com"],
    '{ "hostname": "c.sitio-raro.com" }': ["c.sitio-raro.com"],
    "`https://${id}.sitio-raro.com`": ["sitio-raro.com"],
    "https://yo:clave@d.sitio-raro.com:8080/": ["d.sitio-raro.com"],
    "HTTPS://E.Sitio-Raro.COM": ["e.sitio-raro.com"],
    # Otras formas de empezar
    "ws://a.sitio-raro.com wss://b.sitio-raro.com ftp://c.sitio-raro.com git+ssh://git@d.sitio-raro.com/x": [
        "a.sitio-raro.com", "b.sitio-raro.com", "c.sitio-raro.com", "d.sitio-raro.com"],
    "git://a.sitio-raro.com/x.git": ["a.sitio-raro.com"],
    r'"https\x3a\x2f\x2fa.sitio-raro.com" "https\u003A\u002F\u002Fb.sitio-raro.com"': ["a.sitio-raro.com", "b.sitio-raro.com"],
    r'"Mira:\nhttps://a.sitio-raro.com" "\x22https://b.sitio-raro.com\u0022https://c.sitio-raro.com"': [
        "a.sitio-raro.com", "b.sitio-raro.com", "c.sitio-raro.com"],
    "<script src=//a.sitio-raro.com/x.js> url(//b.sitio-raro.com/x.css) <img src=' //c.sitio-raro.com/x.png'>": [
        "a.sitio-raro.com", "b.sitio-raro.com", "c.sitio-raro.com"],
    # Un navegador y Node aceptan cualquier cantidad de barras, y para los dos lados
    r'"https:///a.sitio-raro.com/" "https:/b.sitio-raro.com" "https:\\n.sitio-raro.com" "https:////d.sitio-raro.com"': [
        "a.sitio-raro.com", "b.sitio-raro.com", "n.sitio-raro.com", "d.sitio-raro.com"],
    r"""'{"u":"https:\\/\\/a.sitio-raro.com"}' "https:\u{2f}\u{0000002F}b.sitio-raro.com" "https\u{3a}//c.sitio-raro.com" """: [
        "a.sitio-raro.com", "b.sitio-raro.com", "c.sitio-raro.com"],
    r'"https:/\x5cn.sitio-raro.com"': ["n.sitio-raro.com"],
    # Dónde termina el nombre
    "(https://a.sitio-raro.com), https://b.sitio-raro.com. <https://c.sitio-raro.com> _https://d.sitio-raro.com_": [
        "a.sitio-raro.com", "b.sitio-raro.com", "c.sitio-raro.com", "d.sitio-raro.com"],
    "https://a.sitio-raro.com,https://b.sitio-raro.com|https://c.sitio-raro.com": [
        "a.sitio-raro.com", "b.sitio-raro.com", "c.sitio-raro.com"],
    "Mira: **usa [esto](https://a.sitio-raro.com).** **https://b.sitio-raro.com** \\url{https://c.sitio-raro.com}": [
        "a.sitio-raro.com", "b.sitio-raro.com", "c.sitio-raro.com"],
    r'"https://a.sitio-raro.com\n" https://b.sitio-raro.com?x=1 https://c.sitio-raro.com#x': [
        "a.sitio-raro.com", "b.sitio-raro.com", "c.sitio-raro.com"],
    # Lo que va antes de la última «@» no es el servidor, tenga lo que tenga y sea del largo que sea
    "\"https://a'@a.sitio-raro.com/\" 'https://a \"<b>`c}@b.sitio-raro.com/'": ["a.sitio-raro.com", "b.sitio-raro.com"],
    '"https://' + "a" * 5000 + '@a.sitio-raro.com/"': ["a.sitio-raro.com"],
    "https://" + "%61" * 500 + ":" + "x," * 500 + "@a.sitio-raro.com/": ["a.sitio-raro.com"],
    " ".join(f'"https://{one * 40}@a.sitio-raro.com/"' for one in ("{", "}", "{}", "${x}", "$", "*", "\\u0061", " ")): [
        "a.sitio-raro.com"] * 8,
    '"https%3A%2F%2F' + "%61%27" * 40 + '%40a.sitio-raro.com%2F"': ["a.sitio-raro.com"],
    "https://%2F&@a.sitio-raro.com": ["a.sitio-raro.com"],
    "https://a.sitio-raro.com/@github.com": ["a.sitio-raro.com"],
    # Una dirección dentro de otra, una vez o varias
    "?u=https%3A%2F%2Fa.sitio-raro.com%2Fx%3Fy&correo=yo@otro-sitio.com": ["a.sitio-raro.com"],
    "?u=https%3A%2F%2Fa.sitio-raro.com&correo=yo@otro-sitio.com": ["a.sitio-raro.com"],
    "?u=https%253A%252F%252Fa.sitio-raro.com%252Fx": ["a.sitio-raro.com"],
    "?u=https%25253A%25252F%25252Fyo%252540a.sitio-raro.com%25252Fx": ["a.sitio-raro.com"],
    "https://%61.sitio%2draro.com/ https://b%2esitio-raro%2ecom": ["a.sitio-raro.com", "b.sitio-raro.com"],
    "https%3A%2F%2Fa.sitio-raro.com%3Fx%40github.com https%253A%252F%252Fb.sitio-raro.com%2523x%40github.com": [
        "a.sitio-raro.com", "b.sitio-raro.com"],
    # Una letra escrita de otra forma es esa letra
    r'"https://a\u002esitio-raro\x2ecom" "https://x\u{40}b.sitio-raro.com" "https://\u0063.sitio-raro.com\x2fx"': [
        "a.sitio-raro.com", "b.sitio-raro.com", "c.sitio-raro.com"],
    # Con dos barras es el texto de un programa dentro de otro; con tres, una barra y la letra
    r'"https:\\x2f\\x2fa.sitio-raro\\x2ecom" "https:\\\x40b.sitio-raro.com/"': ["a.sitio-raro.com", "b.sitio-raro.com"],
    r'"https://a.sitio-raro.com\x@b.sitio-raro.com/"': ["a.sitio-raro.com"],  # la barra termina el servidor
    # Las variables que sean, con lo que sea adentro
    "`https://${a}.${b}.${c}.${d}.${e?.f}.a.sitio-raro.com/`": ["a.sitio-raro.com"],
    "https://" + "${a / b}${c ? '#' : `\\`}" * 9 + ".a.sitio-raro.com/": ["a.sitio-raro.com"],
    # Un correo no tiene puerto ni camino
    """proxy: "yo@a.sitio-raro.com:8080", url: 'git@b.sitio-raro.com/a.git'""": ["a.sitio-raro.com", "b.sitio-raro.com"],
    '"git+https://x\'@a.sitio-raro.com/a.git" git+https://b.sitio-raro.com/a.git': ["a.sitio-raro.com", "b.sitio-raro.com"],
    r'"https://a\U0000002esitio-raro.com" "https://\U0001F4A9.la" "https://a\U000E0100b.sitio-raro.com"': [
        "a.sitio-raro.com", "xn--ls8h.la", "ab.sitio-raro.com"],
    r'"https://\ud83d\udca9.la" "https://a.sitio-raro.com\nMira github.com" "https://b.sitio-raro.com\" x"': [
        "xn--ls8h.la", "a.sitio-raro.com", "b.sitio-raro.com"],
    # Los navegadores y Node quitan los saltos de línea y las tabulaciones
    r'"https://\t\na.sitio-raro.com/" "https://x\r@b.sitio-raro.com/" "https://\"@c.sitio-raro.com/"': [
        "a.sitio-raro.com", "b.sitio-raro.com", "c.sitio-raro.com"],
    r'"https://\"b.sitio-raro.com/"': ["sitio-raro.com"],
    '"https://si\ttio-raro.com/"': ["sitio-raro.com"],
    # Una parte que se sabe al correr
    "`https://a.sitio-raro.com${path}` `https://b.sitio-raro.com:${port}/` \"https://c.sitio-raro.com$path\"": [
        "a.sitio-raro.com", "b.sitio-raro.com", "c.sitio-raro.com"],
    "`https://a.sitio-raro.com${''}:443/` `https://b.sitio-raro.com${path}.json` `https://c.sitio-raro.com:${port}0/`": [
        "a.sitio-raro.com", "b.sitio-raro.com", "c.sitio-raro.com"],
    'https://*.sitio-raro.com https://$SUB.sitio-raro.com {"https://{region}.sitio-raro.com"} https://{{ x }}.sitio-raro.com': [
        "sitio-raro.com", "sitio-raro.com", "sitio-raro.com", "sitio-raro.com"],
    "`https://${id}.sitio-raro.com${path}` `https://${id}.a.sitio-raro.com:${port}/x`": ["sitio-raro.com", "a.sitio-raro.com"],
    "https://${f({a: {b: 1}})}.sitio-raro.com": ["sitio-raro.com"],
    'f"https://{sub}.sitio-raro.com{path}" "https://$SUB.a.sitio-raro.com$RUTA" "https://%s.b.sitio-raro.com/%s"': [
        "sitio-raro.com", "a.sitio-raro.com", "b.sitio-raro.com"],
    '`https://${x ? "a/b" : `c`}.sitio-raro.com`': ["sitio-raro.com"],
    "`https://{${a / b}@a.sitio-raro.com`": ["a.sitio-raro.com"],
    "`https://${id}sitio-raro.com`": ["sitio-raro.com"],
    "`https://${user}:${key}@a.sitio-raro.com/`": ["a.sitio-raro.com"],
    # El valor de una clave
    "host: 'a.sitio-raro.com', apiUrl = `b.sitio-raro.com/v1`, x[\"server\"]: \"c.sitio-raro.com:443\"": [
        "a.sitio-raro.com", "b.sitio-raro.com", "c.sitio-raro.com"],
    "host: 'sitio-raro.com'": ["sitio-raro.com"], 'url: "a.sitio-raro.com/' + "x" * 1000 + '"': ["a.sitio-raro.com"],
    "host: `a.sitio-raro.com:${port}`, url: 'yo:clave@b.sitio-raro.com/x', proxy=\"c.sitio-raro.com${path}\"": [
        "a.sitio-raro.com", "b.sitio-raro.com", "c.sitio-raro.com"],
    "hostname: `${id}.sitio-raro.com`, url: `${id}-1.sitio-raro.com`, url: \"a.sitio-raro.com/un camino d'ella\"": [
        "sitio-raro.com", "sitio-raro.com", "a.sitio-raro.com"],
    'domain:\n    "*.sitio-raro.com"; cookie.domain=".sitio-raro.com"': ["sitio-raro.com", "sitio-raro.com"],
    # Otras letras, como se escriben en el DNS
    "https://ñandú.sitio-raro.com": ["xn--and-6ma2c.sitio-raro.com"],
    "https://ÑANDÚ.sitio-raro.com": ["xn--and-6ma2c.sitio-raro.com"],
    "https://a。sitio-raro．com https://。b.sitio-raro.com。/": ["a.sitio-raro.com", "b.sitio-raro.com"],
    "https://ｓｉｔｉｏ-raro.com": ["sitio-raro.com"],
    "https://sitio\u00ad-ra\u200bro.com": ["sitio-raro.com"],
    "https://si\u2064tio-\u180fra\U000e0100ro\U000e01ef.com https://a.\u3164sitio-raro\u206a.com": [
        "sitio-raro.com", "a.sitio-raro.com"],
    "https://straße.com https://ΟΔΟΣ.com https://οδος.com": ["xn--strae-oqa.com", "xn--pxavbq.com", "xn--pxavbm.com"],
    "https://𝐒𝐢𝐭𝐢𝐨-raro.com https://💩.la https://a.рф": ["sitio-raro.com", "xn--ls8h.la", "a.xn--p1ai"],
    'host: "ñandú.com"': ["xn--and-6ma2c.com"],
    "https://github.com'+a.sitio-raro.com": ["github.com"],
    "https://a.sitio-raro.com，参考 https://b.sitio-raro.com的文档": ["a.sitio-raro.com", "b.sitio-raro.com"],
    # La parte que alguien registró solo puede llevar algunas letras. En las de antes, su dueño acepta lo que quiera
    "https://a_b.sitio-raro.com": ["a_b.sitio-raro.com"],
    "https://-a.sitio-raro.com https://a-.sitio-raro.com https://b.a!b.sitio-raro.com": ["sitio-raro.com"] * 3,
    "https://" + "a" * 70 + ".sitio-raro.com https://a!b.sitio-raro.com:8080/": ["sitio-raro.com", "sitio-raro.com"],
    " ".join(f"https://a{one}b.x.sitio-raro.com/" for one in ",;!~+=&($"): ["x.sitio-raro.com"] * 9,
    "\"https://a'b.sitio-raro.com/\" 'https://a`b\".sitio-raro.com/'": ["sitio-raro.com", "sitio-raro.com"],
    # El alojamiento mismo también es un lugar al que se conecta
    "https://vercel.app": ["vercel.app"],
    "https://example.com.sitio-raro.com": ["example.com.sitio-raro.com"],
}
UNSURE = {  # lo que cuenta, y lo que solo es posible: se compara con las listas, y no se pregunta su fecha
    # Lo que sigue a una variable no reemplaza a lo que va antes
    "`https://a.sitio-raro.com${base}install.sh`": (["a.sitio-raro.com"], ["install.sh"]),
    "`https://a.sitio-raro.com${'/'}payload.zip` `https://b.sitio-raro.com${q}github.com/`": (
        ["a.sitio-raro.com", "b.sitio-raro.com"], ["payload.zip", "github.com"]),
    "https://sitio-raro.com${x}.sitio-raro.com": (["sitio-raro.com"], []),
    "https://github.com.${x}.sitio-raro.com": (["sitio-raro.com"], ["github.com"]),
    "https://sitio-raro.com.${end}": ([], ["sitio-raro.com"]), "https://sitio-raro.com.${a}.co": ([], ["sitio-raro.com"]),
    "https://sitio-raro.co.*/": ([], ["sitio-raro.co"]), "https://sitio-raro.co-${a}": ([], ["sitio-raro.co"]),
    # Lo que va antes de la «@» puede ser el servidor si algo corta el texto ahí
    "https://github.com@a.sitio-raro.com/": (["a.sitio-raro.com"], ["github.com"]),
    "https://github.com,;(x)@a.sitio-raro.com/": (["a.sitio-raro.com"], ["github.com"]),
    "https://github.com,b.sitio-raro.com/": (["sitio-raro.com", "github.com"], []),  # la coma, de un nombre o de una lista
    "https://github.com%2F@a.sitio-raro.com/": (["a.sitio-raro.com"], ["github.com"]),
    '"https://sitio-raro.com,x@github.com".split(",")': (["github.com"], ["sitio-raro.com"]),
    "`https://sitio-raro.com${'/'}@github.com`": (["github.com"], ["sitio-raro.com"]),
    '"https://github.com,' + "a" * 300 + '@a.sitio-raro.com/"': (["a.sitio-raro.com"], ["github.com"]),
    # Con la comilla de antes se sabe dónde termina el texto
    **{f'"https://github.com{one}@a.sitio-raro.com/"': (["a.sitio-raro.com"], ["github.com"]) for one in "' <>`}"},
    "'https://github.com\"@a.sitio-raro.com/'": (["a.sitio-raro.com"], ["github.com"]),
    # Lo que puede terminar la dirección, o ser una letra de ella
    r'"https://github.com\n@a.sitio-raro.com"': (["github.com"], ["a.sitio-raro.com"]),
    r'"https://github.com\"@a.sitio-raro.com" "https://github.com\x22@b.sitio-raro.com"': (
        ["github.com", "github.com"], ["a.sitio-raro.com", "b.sitio-raro.com"]),
    r'"https://github.com\n.sitio-raro.com/"': (["github.com"], ["github.com.sitio-raro.com"]),
    '"https://github.com' + "\\n" * 40 + '@%61.sitio-raro.com/"': (["github.com"], ["a.sitio-raro.com"]),
    '"https%3A%2F%2Fgithub.com\'%40a.sitio-raro.com%2F"': (["a.sitio-raro.com"], ["github.com"]),
    r"`https://\ta.sitio-raro.com.${x}/`": ([], ["a.sitio-raro.com"]),
    # En JavaScript «\@» es «@», y en otros lenguajes la barra se queda. Con «\.» casi siempre es algo que compara
    r"""re.match(r"https://a\.sitio-raro\.com/", x) + 'https://x\@b.sitio-raro.com/'""": (
        [], ["a.sitio-raro.com", "b.sitio-raro.com"]),
    r'"https://github.com\@a.sitio-raro.com/" "https://github.com\.sitio-raro.com/"': (
        ["github.com", "github.com"], ["a.sitio-raro.com", "github.com.sitio-raro.com"]),
    r"curl https://github.com\@a.sitio-raro.com/x": (["github.com"], ["a.sitio-raro.com"]),
    r'host: "github.com\.sitio-raro.com"': (["github.com"], ["github.com.sitio-raro.com"]),
    # Y sin ella, no
    "'https://github.com es de yo@sitio-raro.com": (["github.com"], ["sitio-raro.com"]),
    "'https://github.com es de yo@sitio-raro.com\n'": (["github.com"], ["sitio-raro.com"]),
    "Mira https%3A%2F%2Fgithub.com o yo%40sitio-raro.com": (["github.com"], ["sitio-raro.com"]),
    '"Mira https://github.com o escribe a yo@sitio-raro.com"': (["github.com"], ["sitio-raro.com"]),
    "curl https://github.com'@a.sitio-raro.com/": (["github.com"], ["a.sitio-raro.com"]),
    # El valor de una clave puede ser un correo, o el nombre de un archivo
    'address: "yo@sitio-raro.com"': ([], ["sitio-raro.com"]), 'url: "mailto:yo@sitio-raro.com"': ([], ["sitio-raro.com"]),
    'url: "mailto:yo@sitio-raro.com/x"': ([], ["sitio-raro.com"]),
    "url: `${base}install.sh`": ([], ["install.sh"]),
}
IGNORED = [
    "rows.map(x)", "object.id", "README.md", '"label.team"', "https://example.com", "https://localhost:3000",
    "https://10.0.0.1/", "https://servidor.local", "yo@sitio-raro.com", "https://algo.noexiste",
    # Nombres que no son de nadie
    "https://api.example.com", "https://[::1]:80/", "https://com", "https://co.uk", "https://x.onion", "https://0x7f.1/",
    "https://",
    # Y los que no se saben, o no caben en el DNS
    "https://sitio_raro.com", "https://-.com", "https://a..com", "https://" + "a" * 64 + ".com",
    "https://" + "a." * 130 + "com", "https://sitio-raro.${end}", "https://${host}${path}",
    "https://${host}:8080", "https://<id>.com", "https://\ud800.com", "https://sitio\u202eraro.com",
    # Comparar no es conectarse, y el valor es solo un nombre
    'host === "sitio-raro.com"', 'url: "object.id es uno"',
    r'url: "object.id\nes uno"', 'base: "rows.map(x)"', 'base: "rows.map:x"', "url: object.id",
    "host: 'sitio-raro.com\"", "a //object.id", 'a("x") // object.id', "'a' //object.id", "x = 'a'  //object.id",
    'a.replace(/^https:\\/\\//, "").id',
]
ASIDE = [  # carpetas y archivos que no cuentan
    "test/a.js", "examples/a.js", "docs/a.md", "a.js.map", "a.d.ts", "README.md", "src/README", "LICENSE", "ThirdPartyNotices",
    "SECURITY.md", "changes.rst", "notices.txt",
    "x/CHANGELOG.txt", "src/__tests__/a.js", "src/a.test.ts", "src/a.spec.jsx", "src/a.stories.tsx", "test.js",
    "apps/web-e2e/a.js", "a/Test/b.JS", "website/index.js", "playground/a.ts", "a.d.mts", "a.js.flow",
    ".github/ISSUE_TEMPLATE/a.yml", "package-lock.json", "a/pnpm-lock.yaml", "yarn.lock", "go.sum",
]
IN_CODE = [
    "src/a.js", ".vscode/tasks.json", "a.js", ".env", ".env.local", ".envrc", "Dockerfile", "src/latest/a.js", "src/contest.js",
    "src/history.js", "src/testing.go", "docs.js", "a.ts", "src/map.js", "package.json",
    "app/security.py", "tools/security.sh", "lib/history.rb", "app/notices.py", "changes_worker.py", "readme.yml",
    "license.php",
]
ADDRESS = "https://a.sitio-raro.com"
COMMENTS = [f"// {ADDRESS}", f"   /* {ADDRESS}", f" * {ADDRESS}", f"/** {ADDRESS} */", f"<!-- {ADDRESS} -->",
            f"/*/ {ADDRESS} */", f"/* a */\n// {ADDRESS}"]
CODE = [
    f"a('{ADDRESS}') // x", f"/* a */ a('{ADDRESS}')", f" */ a('{ADDRESS}')", f"/*! a */!function(){{a('{ADDRESS}')}}",
    f"<!-- a --> <a href={ADDRESS}>", f"*gen() {{ a('{ADDRESS}') }}", f"// a\ra('{ADDRESS}')", f"// a\u2028a('{ADDRESS}')",
    f"// a\r\na('{ADDRESS}')", f"/* a\n*/\na('{ADDRESS}')",
]
MEGAS = 2_000_000
SLOW = {  # textos hechos para tardar. Se repiten hasta llenar medio mega, y «<n>» es un número distinto cada vez
    "sin espacios": "a", "esquemas": "https://", "direcciones": "https://a.co ", "sin barra": "https%3A%2F%2Fa,",
    "casi": "https:/", "comillas": '"//a', "claves": "url", "claves abiertas": 'url="', "claves sin fin": 'url="a.co/',
    "claves y puntos": 'url="' + "a." * 30, "claves lejos": "url" + " " * 500, "igual lejos": "url=" + " " * 500,
    "porcentajes": "https" + "%25" * 200, "cincos": "https%" + "25" * 400,
    "nombres con porcentajes": "https://" + "%25" * 90 + " ", "partes": "https://" + "a." * 125 + "com ",
    "guiones": "https://" + "a-" * 140 + " ", "variables": "https://${a}", "variables abiertas": "https://${",
    "variables que no cierran": "https%3A%2F%2F${a", "variables con direcciones": "${https://a}",
    "variables con porcentajes": "${https%3A%2F%2Fa}", "llaves": "https://" + "{" * 290 + " ",
    "llaves cerradas": "https://" + "{}" * 140 + " ", "pesos": "https://" + "$a" * 140 + " ",
    "arrobas": "https://" + "@" * 290 + " ", "letras": "https://ñandú.co ", "muchas letras": "https://" + "ñ" * 240 + ".co ",
    "guiones que no se ven": "https://a" + "\u00ad" * 240 + ".co ", "líneas": "\n", "líneas con dirección": "https://a.co\n",
    "comentarios": "/*", "comentarios de línea": "//a\n", "cierres": "*/https://a.co ", "espacios": " ",
    "finales de línea": "\r", "asteriscos": "*", "menores": "<!--", "distintos": "https://a<n>.co ",
    "distintos con letras": "https://ñ<n>.co ", "distintos y largos": "https://" + "ñ" * 200 + "<n>.co ",
    "distintos y dentro de otra": "https%3A%2F%2Fa<n>.co%2F,",
}
MANY = "".join(chr(0x4E00 + number * 7919 % 20_000) for number in range(240))  # letras que no se repiten
SLOW.update({
    "con todas las letras distintas": f"https://<n>{MANY}.co ", "con muchos principios": "${=//}" * 25 + f"<n>{MANY[:140]}.co",
    "con partes largas": f"https://<n>{MANY[:52]}.{MANY[60:118]}.{MANY[120:178]}.co ",
    "cortos en chino": f"https://<n>{MANY[:12]}.co ", "en ruso": "https://<n>абвгдежзийклмнопрстуфхцчшщъыьэюя.co ",
    "principios sin fin": "${=//}", "principios y nombres": "${=//}a<n>.co@", "variables con clave": '${url="}',
    "arrobas lejos": "https%3A%2F%2Fa ", "claves dentro de otra": "url='url=\"", "llaves dentro de llaves": "https://${{a}{a}",
    "llaves dentro de variables": "https://${" + "{a}" * 70, "muchas barras": "https:" + "\\" * 400, "barras": "\\",
    "barras y comilla": 'https:\\\\\\"', "comillas escapadas": 'url="\\"', "saltos escapados": '"https://a\\n',
    "letras escapadas": "https://" + "\\x61" * 60 + ".co ", "principios escapados": "https\\x3a\\x2f\\x2fa",
    "partes raras": "https://" + "a.-." * 60 + "co ", "acentos": "https://a" + "\u0301\u0323" * 495 + ".co ",
})
LETTERS = "abcdefghijklmnopqrstuvwxyz0123456789"
PAIRS, DOTTED, RUSSIAN = ("".join(f"{one}{dot}{two}*" for one, two in itertools.product(letters, letters)) for letters, dot in (
    (LETTERS, ""), (LETTERS, "."), ("абвгдежзийклмнопрстуфхцчшщъыьэюяёђѓє", "")))
SLOW.update({  # muchos nombres cortos y distintos, que varias direcciones leen otra vez
    "pares": "${=//}" + PAIRS, "pares con punto": "${=//}" + DOTTED, "pares en ruso": ("${'//}" + RUSSIAN) * 5 + "\\t",
    "letras que son dieciocho": "https://<n>" + "\ufdfa" * 990 + ".co ",
    "partes cortas en ruso": "=//" + "ж.ш." * 5 + "{}{'//{a}}",
    "llaves y claves": "${url='}${url=\"}${'//}" + "é.à." * 5 + "рф${a}",
})
SLOW_SERVER = {  # y estos se repiten detrás de un solo «https://»
    "nombres": "a.co{", "nombres distintos": "a<n>.co*", "con otras letras": "ñ<n>.co*", "letras que crecen": "\ufdfa",
    "principios": "${=//}", "arrobas": "a@", "porcentajes": "%61", "letras escapadas": "\\x61", "saltos": "\\n", "llaves": "{",
    "variables": "${a}", "puntos": "a.", "acentos": "\u0301\u0323", "espacios": " a.co",
}
SUFFIXES = {
    "a.b.co.uk": "b.co.uk", "algo.vercel.app": "algo.vercel.app", "x.algo.vercel.app": "algo.vercel.app",
    "sitio-raro.com": "sitio-raro.com", "a.sitio-raro.com": "sitio-raro.com", "alguien.github.io": "alguien.github.io",
    "a.b.c.ck": "b.c.ck", "x.www.ck": "www.ck", "x.city.kawasaki.jp": "city.kawasaki.jp", "a.b.xn--p1ai": "b.xn--p1ai",
    "cubo.s3.amazonaws.com": "cubo.s3.amazonaws.com",
    # Un sufijo, una dirección IP, un nombre reservado, o nada que sirva para preguntar
    "com": None, "co.uk": None, "vercel.app": None, "github.io": None, "x.ck": None, "10.0.0.1": None, "localhost": None,
    "a.local": None, "example.com": None, "a.example.org": None, "a.arpa": None, "a.b.onion": None, "x.noexiste": None,
    "": None, "a..com": None, ".com": None, "sitio_raro.com": None, "a/b.com": None, "sitio-raro.com\n": None,
    "a.com/x?y": None,
}


TOO_MUCH = f'"https://{ADDRESS[8:]}*' + "a.co*" * 5000 + '\\t"' + "${'//}a.co*" * 100  # corto, y con mucho para leer


def names(text, path="a.js"):
    return [place.name for place in addresses_in(text, path)]


def counts(text, path):
    return [place.counts for place in addresses_in(text, path)]


class AddressesTest(unittest.TestCase):
    def test_takes_what_the_code_connects_to(self):
        for text, wanted in {**{text: (wanted, []) for text, wanted in TAKEN.items()}, **UNSURE}.items():
            with self.subTest(text=text[:200]):
                places = list(addresses_in(text, "a.sh"))
                sure, possible = ([one.name for one in places if one.counts is counts] for counts in (True, False))
                self.assertEqual((sure, possible), wanted)

    def test_what_is_only_possible_never_counts(self):
        self.assertEqual(counts("`https://a.sitio-raro.com${base}install.sh`", "src/a.js"), [True, False])
        self.assertEqual(counts("`https://a.sitio-raro.com${base}install.sh`", "test/a.js"), [False, False])

    def test_other_letters_are_written_as_python_writes_them(self):
        random.seed(1)
        for low, high in ((0x80, 0x24F), (0x430, 0x44F), (0x4E00, 0x4E40), (0x4E00, 0x9FFF), (0x1F300, 0x1F5FF)):
            for size in range(1, 40):
                name = "".join(random.choice(("a", "-", chr(random.randint(low, high)))) for _ in range(size)) + "é"
                name = unicodedata.normalize("NFKC", name).lower()
                wanted = "xn--" + name.encode("punycode").decode()
                if name.isprintable() and len(wanted) <= 63 and re.fullmatch("[a-z0-9-]+", wanted):
                    with self.subTest(name=name):
                        self.assertEqual(names(f"https://{name}.sitio-raro.com"), [wanted + ".sitio-raro.com"])

    def test_a_letter_that_is_read_as_a_dot_is_a_dot(self):
        for letter in map(chr, range(0x80, sys.maxunicode)):
            plain = unicodedata.normalize("NFKC", letter).replace("。", ".")
            if "." in plain:
                with self.subTest(letter=hex(ord(letter))):
                    self.assertEqual(names(f"https://sitio-raro{letter}com"), names(f"https://sitio-raro{plain}com"))

    def test_ignores_what_only_looks_like_a_domain(self):
        for text in IGNORED:
            with self.subTest(text=text):
                self.assertEqual(names(text), [])

    def test_says_the_line(self):
        for end in ("\n", "\r\n", "\r", "\u2028"):
            text = end.join(["", f"a('{ADDRESS}')", "", f"// {ADDRESS} {ADDRESS}", "host: 'b.sitio-raro.com'"])
            with self.subTest(end=end):
                self.assertEqual(list(addresses_in(text.replace("a('", "a('\\x0a', '"), "src/a.js")), [
                    Place("a.sitio-raro.com", 2, True), Place("a.sitio-raro.com", 4, False),
                    Place("a.sitio-raro.com", 4, False),
                    Place("b.sitio-raro.com", 5, True)])

    def test_tests_examples_and_documents_do_not_count(self):
        for paths, wanted in ((ASIDE, False), (IN_CODE, True)):
            for path in paths:
                with self.subTest(path=path):
                    self.assertEqual(counts(f"a('{ADDRESS}')", path), [wanted])

    def test_comments_do_not_count(self):
        for texts, wanted in ((COMMENTS, False), (CODE, True)):
            for text in texts:
                with self.subTest(text=text):
                    self.assertEqual(counts(text, "src/a.js"), [wanted])

    def test_hash_is_a_comment_only_in_some_languages(self):
        for path, text, wanted in (
            ("a.sh", f"# {ADDRESS}", False), (".env", f"#API={ADDRESS}", False), ("Dockerfile", f"# {ADDRESS}", False),
            ("a.yml", f"  # {ADDRESS}", False), ("a.sh", f"*) curl {ADDRESS} ;;", True), ("a.sh", f"curl {ADDRESS} # x", True),
            ("a.sh", f"//usr/bin/curl {ADDRESS}", True), ("a.py", f"/* {ADDRESS}", True), ("a.py", f" * {ADDRESS}", False),
            ("a.rb", f"//{ADDRESS}", True),
            ("a.yml", f"  // {ADDRESS}", True), ("a.php", f"// {ADDRESS}", False), ("a.kts", f"// {ADDRESS}", False),
            ("a.ts", f"#url = '{ADDRESS}'", True), ("a.css", f"#a {{ background: url({ADDRESS}) }}", True),
            ("a.c", f'#define A "{ADDRESS}"', True),
        ):
            with self.subTest(path=path, text=text):
                self.assertEqual(counts(text, path), [wanted])

    def test_page_and_author_of_a_package_do_not_count(self):
        package = {
            "homepage": "https://pagina.sitio-raro.com", "author": {"url": "https://autor.sitio-raro.com"},
            "repository": "git+https://dos.sitio-raro.com/x.git https://codigo.sitio-raro.com",
            "bugs": "https://fallas.sitio-raro.com",
            "scripts": {"postinstall": "curl https://guion.sitio-raro.com https://dos.sitio-raro.com"},
        }
        wanted = {"pagina.sitio-raro.com": False, "autor.sitio-raro.com": False, "fallas.sitio-raro.com": False,
                  "codigo.sitio-raro.com": False, "guion.sitio-raro.com": True, "dos.sitio-raro.com": True}
        text = json.dumps(package, indent=2)
        self.assertEqual({one.name: one.counts for one in addresses_in(text, "x/package.json")}, wanted)
        self.assertEqual({one.name: one.counts for one in addresses_in(text, "x/otro.json")}, dict.fromkeys(wanted, True))
        self.assertEqual({one.line for one in addresses_in(text, "package.json") if one.name == "guion.sitio-raro.com"}, {9})
        # Cada lugar por separado: el que cuenta es el del comando. En un JSON puede ir un «\u2028» como es
        text = '{"homepage": "%s",\n"x": ["%s", {"author": "%s"}],\n"bugs": "It\\u0027s\u2028\\\\u0060 %s"}\n'
        text %= (ADDRESS,) * 4
        self.assertEqual([one.counts for one in addresses_in(text, "package.json")], [False, True, True, False])
        # También si en el comando está escrito de otra forma
        script = r"node -e 'get(`https:\x2f\x2fa\u002esitio-raro.com`)'"
        text = json.dumps({"homepage": ADDRESS, "scripts": {"postinstall": script}})
        self.assertEqual(counts(text, "package.json"), [False, True])
        # Lo que no se entiende cuenta
        home = '"homepage": "https://pagina.sitio-raro.com"'
        for text in (f"{{{home}", f"{{{home}}} x", f"{{{home},}}", f"[{{{home}}}]", f'{{"a": {{{home}}}}}',
                     f'{{{home} "x": 1}}', f'{{{home}, "x" 1}}', f'{{{home}, "x": {"[" * 100_000}'):
            with self.subTest(text=text[:60]):
                self.assertEqual(counts(text, "package.json"), [True])

    def test_a_file_made_to_be_slow_takes_little(self):
        for before, pieces in (("", SLOW), ("https://", SLOW_SERVER)):
            for what, piece in pieces.items():
                self.check_time(what, before, piece)
        self.check_time("pares en ruso, dos veces", "'https://", RUSSIAN, "\\t'")

    def check_time(self, what, before, piece, after=""):
        times = MEGAS // 4 // len(piece)
        many = (piece.replace("<n>", str(number)) for number in range(times)) if "<n>" in piece else [piece] * times
        text = before + "".join(many) + after
        with self.subTest(what=what, before=before):
            start = time.process_time()
            with contextlib.suppress(TooMuchWork):
                for _ in addresses_in(text, "src/a.js"):
                    pass
            self.assertLess(time.process_time() - start, 1.5)

    def test_a_file_that_is_too_much_work_is_not_read_whole(self):
        """Y lo dice, porque no se sabe qué más tiene. Lo que se encontró antes ya salió."""
        many = "".join(f"a{number}.co*" for number in range(200))
        far = f"{ADDRESS}\n" + "${'//}" * 300 + "/" + "a" * 100_000  # todos buscan dónde termina el texto en el que están
        for text in (f"{ADDRESS}\n" + "${'//}" * 200 + many, f"{ADDRESS}\n" + ("${'//}" + many) * 20, TOO_MUCH, far, far + "'",
                     f"{ADDRESS}\n" + '${url="}' * 300, f"{ADDRESS}\n'//" + "é.à.ñ.co*" * 1000):  # con otras letras tarda más
            with self.subTest(text=text[:60]):
                found = []
                with self.assertRaises(TooMuchWork):
                    for place in addresses_in(text, "src/a.js"):
                        found.append(place.name)
                self.assertIn("a.sitio-raro.com", found)
        found = []
        with self.assertRaises(TooMuchWork):  # no espera a terminar la dirección
            for place in addresses_in(f"'//a.sitio-raro.com*{'a.co*' * 5000}b.sitio-raro.com", "src/a.js"):
                found.append(place.name)
        self.assertEqual(found, ["a.sitio-raro.com", "a.co"])

    def test_a_file_of_a_project_is_read_whole(self):
        """Los que más direcciones tienen: una lista, y datos en una sola línea."""
        for one in ("https://a{}.co\n", "https://a{}.co ", '{{"t":"Mira https://a{}.co ya"}},{{"p":"x/y"}},',
                    '"https://a{}.co/x",', "`https://${{a / b}}.a{}.co`;"):
            with self.subTest(one=one):
                self.assertEqual(len(set(names("".join(one.format(number) for number in range(20_000))))), 20_000)
        self.assertEqual(names("'//" + "e.a.n.co*" * 1000), ["e.a.n.co"])
        self.assertEqual(names('"https://b.co@ñandú.co\\t"'), ["xn--and-6ma2c.co", "b.co"])  # corto, y se lee varias veces

    def test_a_long_address_does_not_fill_the_memory(self):
        """Python guarda algo por cada vuelta de un grupo que se repite: con 2 MB de «{}» eran 600 MB."""
        for start in ("https:", "https%", 'x = "https://', "https%3A%2F%2F", "https://${", "url='", "\\"):
            for piece in ("{", "{}", "{a}", "\\n", '\\"', "%61", "25", "%2f", "/", "\\", "a.", "*", "a.co*", "\\x61", " "):
                with self.subTest(start=start, piece=piece):
                    text = start + piece * (100_000 // len(piece)) + "'\""
                    tracemalloc.start()
                    with contextlib.suppress(TooMuchWork):
                        names(text)
                    peak = tracemalloc.get_traced_memory()[1]
                    tracemalloc.stop()
                    self.assertLess(peak, 4_000_000)

    def test_nothing_of_a_file_stays_in_the_memory(self):
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        names(ADDRESS)
        before = tracemalloc.get_traced_memory()[0]
        for number in range(8):
            for form in ('"https://{}.co"', "https://{}.co ", '"https://a.co/{}"', 'url="{}.co"', '"https://{}.co\\t"',
                         "https%3A%2F%2F{}.co "):
                names(form.format(str(number) + "\U0001f300" * 100_000))
        self.assertLess(tracemalloc.get_traced_memory()[0] - before, 1_000_000)

    def test_a_name_with_thousands_of_different_letters_takes_little(self):
        """Escribirlo como en el DNS cuesta cuatro veces más por el doble de letras."""
        name = "".join(chr(0x4E00 + number * 7919 % 20_000) for number in range(100_000))
        start = time.process_time()
        self.assertEqual(names(f'url="{name}.com" {ADDRESS}'), ["a.sitio-raro.com"])
        self.assertLess(time.process_time() - start, 1)

    def test_two_megabytes_without_spaces(self):
        text = "a.b(c.d);" * (MEGAS // 9) + ADDRESS
        start = time.process_time()
        self.assertEqual(names(text), ["a.sitio-raro.com"])
        self.assertLess(time.process_time() - start, 2)

    def test_a_path_made_to_be_slow_takes_little(self):
        """La de un archivo .tgz puede tener cualquier largo."""
        for path in (".test.a" * 70_000 + "!", "a/" * 250_000, "third" * 100_000):
            with self.subTest(path=path[:12]):
                start = time.process_time()
                self.assertEqual(counts(ADDRESS, path), [True])
                self.assertLess(time.process_time() - start, 3)

    def test_a_package_made_to_be_slow_takes_little(self):
        for what, text in {
            "un número": '{"homepage": "https://a.co", "x": ' + "9" * MEGAS + "}", "corchetes": "[" * MEGAS,
            "nombres": json.dumps({"x": [f"https://{number}{MANY[:50]}.co" for number in range(8000)]}, ensure_ascii=False),
            "hondo": '{"homepage":' + '{"a":' * 900 + '"https://a.co"' + "}" * 901,
            "páginas": json.dumps({"homepage": ["https://a.co/x"] * 100_000}),
            "claves": '{"bugs":"//a.co"' + ',"bugs":"//a.co"' * 100_000 + "}",
        }.items():
            with self.subTest(what=what):
                start = time.process_time()
                names(text, "package.json")
                self.assertLess(time.process_time() - start, 5)


class ListsTest(unittest.TestCase):
    def test_registrable(self):
        for name, wanted in SUFFIXES.items():
            with self.subTest(name=name):
                self.assertEqual(registrable(name), wanted)

    def test_shared_hosting(self):
        for name, wanted in {
            "algo.vercel.app": True, "a.algo.vercel.app": True, "vercel.app": True, "alguien.github.io": True,
            "cubo.s3.amazonaws.com": True,
            "sitio-raro.com": False, "amazonaws.com": False, "a.co.uk": False, "com": False, "x.noexiste": False, "": False,
        }.items():
            with self.subTest(name=name):
                self.assertIs(is_shared(name), wanted)

    def test_a_name_covers_its_subdomains(self):
        known = {"sitio-raro.com", "algo.vercel.app"}
        for name, wanted in {
            "sitio-raro.com": "known", "a.b.sitio-raro.com": "known", "x.algo.vercel.app": "known", "otro.vercel.app": None,
            "otro-sitio-raro.com": None, "sitio-raro.com.co": None, "com": None, "webhook.site": "pass_through",
            "x.oastify.com": "pass_through",
            "github.com": None,
        }.items():
            with self.subTest(name=name):
                self.assertEqual(kind_of(name, known), wanted)
        self.assertEqual(kind_of("a.webhook.site", {"webhook.site"}), "known")

    def test_rdap_server(self):
        self.assertEqual(rdap_server("sitio-raro.com"), "https://rdap.verisign.com/com/v1/")
        self.assertEqual(rdap_server("a.sitio-raro.org"), rdap_server("org"))
        for name in ("sitio-raro.io", "sitio-raro.kg", "x.noexiste", ""):  # .kg solo tiene un servidor sin cifrar
            self.assertIsNone(rdap_server(name))

    def test_lists_are_read_only_when_needed(self):
        """npm-guard arranca con cada instalación."""
        with mock.patch("builtins.open", side_effect=AssertionError), \
                mock.patch.object(lists_store, "read", side_effect=AssertionError):
            fresh = importlib.util.module_from_spec(importlib.util.spec_from_file_location("fresh", domains.__file__))
            sys.modules["fresh"] = fresh
            self.addCleanup(sys.modules.pop, "fresh")
            with mock.patch("io.open_code", io.FileIO):  # con esa, Python lee los programas
                fresh.__spec__.loader.exec_module(fresh)
            self.assertEqual(list(fresh.addresses_in("rows.map(x) // nada", "a.js")), [])
            asked = (fresh.known_names, lambda: fresh.registrable("a.com"), lambda: list(fresh.addresses_in(ADDRESS, "a.js")))
            for ask in asked:
                self.assertRaises(AssertionError, ask)

    def test_lists_are_what_they_should_be(self):
        for name in ("known.txt", "pass_through.txt"):
            lines = [line for line in (DATA / name).read_text("utf-8").splitlines() if not line.startswith("#")]
            self.assertEqual(lines, sorted(set(lines)), name)
            for one in lines:
                self.assertEqual(registrable(one), one)
                self.assertFalse(is_shared(one), one)
        self.assertGreater(len(known_names()), 100)
        self.assertIn("moika[.]tech".replace("[.]", "."), known_names())
        for name in known_names():
            self.assertEqual(kind_of(name, ()), None)
        for name in ("github.com", "npmjs.org", "google.com", "vercel.com", "cloudflare.com", "discord.com", "evil.com",
                            "npmx.dev"):
            self.assertIsNone(kind_of(name, known_names()))
        servers = [line.split() for line in (DATA / "rdap.txt").read_text("utf-8").splitlines() if not line.startswith("#")]
        self.assertEqual({len(one) for one in servers}, {2})
        self.assertEqual([url for _, url in servers if not (url.startswith("https://") and url.endswith("/"))], [])
        self.assertEqual(len({one[0] for one in servers}), len(servers))
        for name in ("suffixes.txt", "shared_hosting.txt"):
            self.assertIn("https://mozilla.org/MPL/2.0/", (DATA / name).read_text("utf-8"))


class EffectiveListsTest(unittest.TestCase):
    """Las listas actualizadas en etc/lists valen más que las de fábrica; si falta una, se usa la de fábrica."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.overlay = Path(folder.name)
        self.addCleanup(setattr, domains, "OVERLAY", domains.OVERLAY)

    def factory(self, name):
        return frozenset(line for line in (DATA / name).read_text("utf-8").split("\n")
                         if line and not line.startswith("#"))

    def test_known_and_pass_through_come_from_the_overlay(self):
        (self.overlay / "known.txt").write_text("# actualizada\nsolo-actualizado.example\n", "utf-8")
        (self.overlay / "pass_through.txt").write_text("# actualizada\npaso-nuevo.example\n", "utf-8")
        domains.OVERLAY = str(self.overlay)
        self.assertIn("solo-actualizado.example", domains.known_names())
        self.assertNotIn("moika.tech", domains.known_names())
        self.assertEqual(kind_of("x.solo-actualizado.example", domains.known_names()), "known")
        self.assertEqual(kind_of("x.paso-nuevo.example", ()), "pass_through")
        self.assertIsNone(kind_of("webhook.site", ()))

    def test_rdap_comes_from_the_overlay(self):
        (self.overlay / "rdap.txt").write_text("# versión 1.\nsolo https://rdap.solo.example/v1/\n", "utf-8")
        domains.OVERLAY = str(self.overlay)
        self.assertEqual(rdap_server("x.solo"), "https://rdap.solo.example/v1/")
        self.assertIsNone(rdap_server("sitio-raro.com"))

    def test_suffixes_and_shared_hosting_come_from_the_overlay(self):
        (self.overlay / "suffixes.txt").write_text("# versión 1.\nsolo\n", "utf-8")
        (self.overlay / "shared_hosting.txt").write_text("# versión 1.\ncompartido.solo\n", "utf-8")
        domains.OVERLAY = str(self.overlay)
        self.assertEqual(registrable("a.b.solo"), "b.solo")
        self.assertTrue(is_shared("x.algo.compartido.solo"))
        self.assertEqual(registrable("x.algo.compartido.solo"), "algo.compartido.solo")
        self.assertIsNone(registrable("a.sitio.com"))

    def test_a_list_missing_from_the_overlay_uses_the_factory_one(self):
        (self.overlay / "known.txt").write_text("solo-actualizado.example\n", "utf-8")
        domains.OVERLAY = str(self.overlay)
        self.assertEqual(domains.known_names(), frozenset({"solo-actualizado.example"}))
        self.assertEqual(domains._listed("suffixes.txt"), self.factory("suffixes.txt"))
        self.assertEqual(rdap_server("sitio-raro.com"), "https://rdap.verisign.com/com/v1/")

    def test_without_the_overlay_folder_the_factory_lists_are_used(self):
        for overlay in (str(self.overlay / "no-existe"), None, ""):
            with self.subTest(overlay=overlay):
                domains.OVERLAY = overlay
                self.assertEqual(domains.known_names(), self.factory("known.txt"))


PSL = """// This Source Code Form is subject to the terms of the Mozilla Public
// License, v. 2.0.
// VERSION: 2027-01-02_03-04-05_UTC
// ===BEGIN ICANN DOMAINS===
// com : https://pagina.example <alguien@pagina.example>
com
uk
co.uk
*.ck
!www.ck
рф
// ===END ICANN DOMAINS===
// ===BEGIN PRIVATE DOMAINS===
vercel.app
*.nube.com
// ===END PRIVATE DOMAINS===
"""
IANA = {"publication": "2027-01-02T03:04:05Z", "services": [
    [["uk", "com"], ["http://rdap.nic.example/", "https://rdap.nic.example/v1/"]], [["ck"], ["http://rdap.ck.example/"]]]}


def archive(*reports):
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as file:
        for number, report in enumerate(reports, 1):
            file.writestr(f"MAL-2027-{number}.json", report if isinstance(report, str) else json.dumps(report))
        file.writestr("GHSA-aaaa-bbbb-cccc.json", json.dumps({"details": "https://vulnerable.com"}))
    return raw.getvalue()


class UpdateTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        old = {"suffixes.txt": "com co.uk *.ck !www.ck uk xn--p1ai", "shared_hosting.txt": "vercel.app viejo.com",
               "rdap.txt": "com https://viejo.example/", "known.txt": "malo.com", "pass_through.txt": "webhook.site"}
        for name, lines in old.items():
            (self.folder / name).write_text("# antes\n" + "\n".join([lines] if name == "rdap.txt" else lines.split()) + "\n")
        self.answers = {update_domains.SUFFIXES: PSL.encode(), update_domains.SERVERS: json.dumps(IANA).encode(),
                                update_domains.OSV: archive()}
        self.asked = []

    def download(self, url, body, timeout, limit, accept="*/*"):
        self.asked.append(url)
        if isinstance(self.answers[url], Exception):
            raise self.answers[url]
        return bytearray(self.answers[url])

    def update(self, *options):
        said = io.StringIO()
        with mock.patch.object(update_domains, "download", self.download), contextlib.redirect_stdout(said), \
                contextlib.redirect_stderr(said):
            code = update_domains.main(options, self.folder)
        return code, said.getvalue()

    def lines(self, name):
        return [line for line in (self.folder / name).read_text("utf-8").splitlines() if not line.startswith("#")]

    def test_writes_the_lists_and_says_what_changed(self):
        code, said = self.update()
        self.assertEqual(code, 0, said)
        self.assertEqual(self.asked, [update_domains.SUFFIXES, update_domains.SERVERS])
        self.assertEqual(self.lines("suffixes.txt"), ["com", "uk", "co.uk", "*.ck", "!www.ck", "xn--p1ai"])
        self.assertEqual(self.lines("shared_hosting.txt"), ["vercel.app", "*.nube.com"])
        self.assertEqual(self.lines("rdap.txt"), ["com https://rdap.nic.example/v1/", "uk https://rdap.nic.example/v1/"])
        self.assertEqual(self.lines("known.txt"), ["malo.com"])
        self.assertIn("suffixes.txt: sin cambios\n", said)
        self.assertIn("shared_hosting.txt: 1 de más (*.nube.com) y 1 de menos (viejo.com)\n", said)
        self.assertIn("rdap.txt: 2 de más", said)
        head = (self.folder / "suffixes.txt").read_text("utf-8")
        for text in ("2027-01-02_03-04-05_UTC", "Mozilla Public License, v. 2.0", update_domains.SUFFIXES):
            self.assertIn(text, head)
        self.assertNotIn("alguien@", head)
        self.assertIn("2027-01-02T03:04:05Z", (self.folder / "rdap.txt").read_text("utf-8"))

    def test_changes_nothing_if_a_list_is_odd_and_says_which_and_why(self):
        before = {file.name: file.read_text() for file in self.folder.iterdir()}
        few, without = json.dumps({**IANA, "services": []}).encode(), PSL.replace("\ncom\n", "\n").encode()
        short = {few: "a rdap.txt le faltarían muchas líneas: tenía 1 y quedaría con 0",
                 without: "a suffixes.txt le faltarían muchas líneas: tenía 6 y quedaría con 5"}
        for url, answer in (
            (update_domains.SUFFIXES, TimeoutError("tarde")), (update_domains.SERVERS, OSError("sin\x1b red")),
            (update_domains.SUFFIXES, b""), (update_domains.SUFFIXES, b"\xff"),
            (update_domains.SUFFIXES, b"<html>"), (update_domains.SUFFIXES, PSL.replace("co.uk", "co uk").encode()),
            (update_domains.SUFFIXES, PSL.replace("co.uk", "a/b").encode()),
            (update_domains.SUFFIXES, PSL.replace("co.uk", "a.*.uk").encode()),
            (update_domains.SUFFIXES, PSL.replace("co.uk", "a." * 12 + "uk").encode()),
            (update_domains.SUFFIXES, without),
            (update_domains.SERVERS, b"{"), (update_domains.SERVERS, b"[]"), (update_domains.SERVERS, few),
            (update_domains.SERVERS, json.dumps(IANA).replace("/v1/", "/v1/ x").encode()),
            (update_domains.SERVERS, b"[" * 100_000),
        ):
            with self.subTest(url=url, answer=answer[:40] if isinstance(answer, bytes) else answer):
                with mock.patch.dict(self.answers, {url: answer}):
                    code, said = self.update("--osv")
                self.assertEqual(code, 1)
                which = "la Public Suffix List" if url == update_domains.SUFFIXES else "la lista de IANA"
                why = f"no se pudo bajar {which} ({answer!a})" if isinstance(answer, Exception) else f"no se entendió {which} ("
                self.assertIn(f"No se cambió nada: {short.get(answer, why)}", said)
                self.assertEqual({file.name: file.read_text() for file in self.folder.iterdir()}, before)

    def test_new_domains_of_osv_are_only_shown(self):
        fields = {"iocs": {"domains": ["a.nuevo-uno.com", "malo.com", 7], "urls": ["hxxps://nuevo-dos[.]com/x"]}}
        self.answers[update_domains.OSV] = archive(
            {"database_specific": fields, "details": "Baja https://nuevo-uno.com/x y avisa a https://github.com/x"},
            {"affected": [{"database_specific": {"indicators": {"second_stage": [{"url": "http://nuevo-tres.com:80/x"}]}}}],
             "details": "usa rows.map, https://a.malo.com, https://x.webhook.site y https://algo.vercel.app"},
            {"details": "https://retirado.com", "withdrawn": "2027-01-01T00:00:00Z"},
            {"details": "nuevo-uno[.]com, y https://b.nuevo-uno[.]com"},
            "{", "[]", {"details": 7, "database_specific": [], "affected": 3},
            json.dumps({"details": "https://grande.com"}) + " " * update_domains.MAX_REPORT, {"details": TOO_MUCH})
        (self.folder / "left-out.txt").write_text("# servicios\ngithub.com\n")
        before = (self.folder / "known.txt").read_text()
        with mock.patch.object(update_domains, "LEFT_OUT", self.folder / "left-out.txt"):
            code, said = self.update("--osv")
        self.assertEqual(code, 0, said)
        self.assertEqual(re.findall(r"^  (.*)$", said, re.M), [
            "nuevo-dos[.]com, en 1 (MAL-2027-1)", "nuevo-tres[.]com, en 1 (MAL-2027-2)", "nuevo-uno[.]com, en 2 (MAL-2027-1)"])
        self.assertIn("5 reportes no se pudieron leer", said)
        self.assertEqual((self.folder / "known.txt").read_text(), before)

    def test_osv_that_cannot_be_read_is_not_nothing_new(self):
        for answer, why in ((OSError("sin red"), "OSError('sin red')"), (b"", "BadZipFile("), (b"PK", "BadZipFile("),
                            (archive()[:-30], "BadZipFile("), (archive(), "no tiene reportes")):
            self.answers[update_domains.OSV] = answer
            code, said = self.update("--osv")
            self.assertEqual(code, 1)
            self.assertIn("No se pudo leer OSV, y no se sabe si hay dominios nuevos: ", said)
            self.assertIn(why, said)

    def test_what_was_left_out_is_not_in_the_list(self):
        left_out = update_domains.listed(update_domains.LEFT_OUT)
        self.assertGreater(len(left_out), 100)
        self.assertEqual(left_out & known_names(), set())
        self.assertIn("github.com", left_out)

    def test_other_options_are_refused(self):
        code, said = self.update("--otra")
        self.assertEqual((code, self.asked), (2, []))
        self.assertIn("Uso:", said)


if __name__ == "__main__":
    unittest.main()
