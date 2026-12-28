"""Las opciones que protegen a la persona, con cada espera que se puede elegir, y las tablas sencillas de cada formato. Cómo se
lee cada archivo está en test_user_config.py, en test_checks.zsh y en test_npm_guard.py: los tres usan los mismos lectores."""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src" / "lib"))

from config_readers import SETTINGS, Document, NotUnderstood, approves_everyone, pairs_in, parse, settings  # noqa: E402
from wait_days import CHOICES  # noqa: E402


class SettingsTest(unittest.TestCase):
    def test_wait_is_written_in_the_unit_of_each_manager(self):
        for part, name, values in (
            ("npm", "min-release-age", ("1", "3", "7", "14", "30")),
            ("pnpm", "minimumReleaseAge", ("1440", "4320", "10080", "20160", "43200")),
            ("bun", "minimumReleaseAge", ("86400", "259200", "604800", "1209600", "2592000")),
            ("yarn", "npmMinimalAgeGate", ("1440", "4320", "10080", "20160", "43200")),
        ):
            for days, value in zip(CHOICES, values):
                with self.subTest(part=part, days=days):
                    wait, *others = settings(part, days)
                    self.assertEqual((wait.name, wait.value), (name, value))
                    self.assertEqual(others, [*SETTINGS[part][1:]])
        self.assertEqual(settings("zshrc", 30), ())

    def test_seven_is_the_usual(self):
        for part in SETTINGS:
            self.assertEqual(settings(part), SETTINGS[part])
            self.assertEqual(settings(part, 7), SETTINGS[part])

    def test_what_is_enough_follows_the_number(self):
        for days in CHOICES:
            wait = settings("npm", days)[0]
            for number in ("0", "1", "2", "7", "29", "30", "31", "400"):
                with self.subTest(days=days, number=number):
                    is_enough = int(number) >= days
                    self.assertEqual((wait.is_enough(number), wait.is_weaker(number)), (is_enough, not is_enough))
            for odd in ("", "7d", "-1", "x", "9" * 400):
                self.assertEqual((wait.is_enough(odd), wait.is_weaker(odd)), (False, False))


class PairsTest(unittest.TestCase):
    """Cada formato tiene sus signos. Leer uno con los del otro esconde lo que sigue."""

    def test_yaml(self):
        for text, wanted in (
            ("", {}), ("{}", {}), ("{ }", {}), ("a: b", {"a": "b"}), ("a: b\nc: 'd e' # f\n\"@s/g\": \"h\"",
                                                                      {"a": "b", "c": "'d e'", "@s/g": '"h"'}),
            ("a: b#c\nd: e # f", {"a": "b#c", "d": "e"}), ("a: 'b,c'\nd: x:#y", {"a": "'b,c'", "d": "x:#y"}),
            ("a : -x\nb-c: =", {"a": "-x", "b-c": "="}),
            ("a@1: true\nnx@21.6.4 || 21.6.5: false\n'b@>=1 <2': x", {"a@1": "true", "nx@21.6.4 || 21.6.5": "false",
                                                                      "b@>=1 <2": "x"}),
            ("{a: b, c: d}", {"a": "b", "c": "d"}), ("{a: b#c, d: e=f}", {"a": "b#c", "d": "e=f"}),
            ("{ a : 'b, c' ,d: e, }", {"a": "'b, c'", "d": "e"}),
            ('{"a":"b","@s":\'c\'}', {"a": '"b"', "@s": "'c'"}), ("{a: b, # c: d\ne: f # g\n, h:\ni}",
                                                                  {"a": "b", "e": "f", "h": "i"}),
            ("{a: {b: c}, d: e}", {"a": "{b: c}", "d": "e"}), ("{a: b # c\n}", {"a": "b"}), ("{a: b, # c\n}", {"a": "b"}),
            ("{ }", {}),
        ):
            with self.subTest(text=text):
                self.assertEqual(pairs_in(text, "pnpm"), wanted)
        for text in (
            "{a: b#c d, e: f}", "a: b#c d\ne: f", "{a: b,#c\nd: e}", "{a: 'b'#c\n, d: e}", "a: 'b'#c", "a=b", "a = b", "{a=b}",
            "{a: b, c = d}", "a:b", "{a:b}",
            "{a: b: c}", "a: b: c", "{a: b:}", "a: b:", "{a: b\nc: d}", "a: b, c: d", "a: b,c", "{a: b,, c: d}", "{,}", "{a}",
            "{a: }", "a:", "a: -", "{a: -, b: c}", "a: |\nb: c",
            "a: >\nb: c", "a: *b", "a: &b c", "a: !b", "a: %b", "a: @b", "a: `b", "a: #b", "a: ,b", "a: ? b", "a: [b]",
            "- a: b", "- : b", "{- : b}", "? a: b", "a: b\na: c",
            "{a: b, a: c}", "a: \"b\\x41\"", "a: 'b''c'", "a: it's", "\xa0a: b", "a\xa0: b", "a: b\xa0", "{a: b\u3000, c: d}",
            "{a: b} c", "{a: b}, c: d}",
            # Adentro de otra tabla también hay textos: el signo que la cierra puede ser parte de uno
            "{a: {b: 'c}, d: ' }, e: f, g: h', i: j}", "{a: {b: it's}, c: d}", "{a: {b: c d}, e: f}", "{a: {b: {c: d}}}",
            "{a: {b}}",
            # La que cierra está en un comentario: para YAML la tabla sigue en las líneas de abajo
            "{a: b #c}", "{a: b, #c}", "{a: b #}", "{ #c}", "{a: b,\nc: d #e}", "{a: {b: c #d}}", "{a: {b: c #d}\n, e: f}}",
        ):
            with self.subTest(text=text):
                self.assertIsNone(pairs_in(text, "pnpm"))

    def test_toml(self):
        for text, wanted in (
            ("", {}), ("{}", {}), ('a = "b"\n"@s" = \'c\'\nd=true', {"a": '"b"', "@s": "'c'", "d": "true"}),
            ("{a = 1, b = 'c # d'}", {"a": "1", "b": "'c # d'"}),
            ('{ url = "x", token = "y" }', {"url": '"x"', "token": '"y"'}),
            ('{a = {b = "c # d"}, e = 1_000}', {"a": '{b = "c # d"}', "e": "1_000"}),
        ):
            with self.subTest(text=text):
                self.assertEqual(pairs_in(text, "bun"), wanted)
        for text in (
            'a: "b"', "a: b", "{a: 1}", '{a: 1, b = 2}', "a = b#c", "{a = b#c, d = 1}", "a = 1, b = 2", "{a = 1\nb = 2}",
            "a = 1\na = 2", "a = [1]", 'a = "b\\u0041"',
            "a.b = 1", 'a = """b"""', "a = https://x.example/",
            "{a = {b = 'c}, d = ' }, e = 1, f = {g = ', h = {i = '}, j = 2}",
        ):
            with self.subTest(text=text):
                self.assertIsNone(pairs_in(text, "bun"))

    def test_npmrc_has_no_tables(self):
        self.assertEqual(pairs_in("", "npm"), {})
        for text in ("a=b", "a: b", "{a: b}", "{a = 1}", "disable=true", "x"):
            self.assertIsNone(pairs_in(text, "npm"), text)

    def test_yarn_writes_yaml(self):
        self.assertEqual(pairs_in("a: b#c\n'd': {e: f}", "yarn"), {"a": "b#c", "d": "{e: f}"})
        self.assertIsNone(pairs_in("a = 1", "yarn"))

    def test_long_text_takes_time_in_proportion(self):
        size = 200_000
        start = time.process_time()
        for text in ("a: " + ":" * size, "a" * size, "a@" + "1 || " * size, "a: b" + " " * size + "c",
                     "{a: b" + " # c\n" * size + "}",
                     "{a: b" + " " * size + "c}", "{" * size + "}", "{a: " * size + "}", "a = " + '"b"' * size, "'" * size,
                     "a: b\n" * size,
                     "{" + "a: {b: c}, " * size + "}"):
            for part in ("pnpm", "bun"):
                pairs_in(text, part)
        self.assertLess(time.process_time() - start, 5)

    def test_comment_of_yaml(self):
        """Solo lo es con un espacio antes, también después de dos puntos."""
        for line, wanted in (("x: a:#b, c", "a:#b, c"), ("x: a#b", "a#b"), ("x: a # b", "a"), ("x: a\t# b", "a"),
                             ("x: # b", ""), ("x: 'a #' # b", "'a #'")):
            with self.subTest(line=line):
                self.assertEqual(parse("pnpm", Document(line.encode())).found["x"].value, wanted)
        self.assertEqual(parse("pnpm", Document("x:\n  \xa0a: b\xa0 \n".encode())).found["x"].value, "\xa0a: b\xa0")


class YamlTest(unittest.TestCase):
    """~/.yarnrc.yml, el config.yaml de pnpm y el pnpm-workspace.yaml de un proyecto: los lee el mismo lector."""

    OURS = {"yarn": "npmMinimalAgeGate: 10080\nenableScripts: false\n", "pnpm": "minimumReleaseAge: 10080\n"}

    def read(self, part, text):
        return parse(part, Document(text.encode())).found

    def test_what_is_left_open_is_not_understood(self):
        """yarn y pnpm siguen leyendo un texto o una lista sin cerrar en las líneas de abajo, aunque no tengan sangría."""
        for start, end in (
            ('a: "b', '"'), ("a: 'b", "'"), ("a: [b,", "]"), ("a: {b: 1,", "}"), ('a:\n  b: "c', '"'), ('a:\n  - "b', '"'),
            ('a:\n- - "b', '"'), ('a:\n  - b: "c', '"'), ('a:\n  "b": "c', '"'), ('a:\n  b "c: "d', '"'),
            ('a:\n  b://c: "d', '"'), ('a:\n  \xa0b: "c', '"'), ('a: "b\\"', '"'), ('a: "b"# "c', '"'),
            ('a: ["]"', "]"), ('a: [b", "]', '"]'), ('a: [b "c, " d]', '"]'), ("a: [b # ]", "]"), ("a: [[b]", "]"),
            ("a: {b: [c}", "]}"), ("a:\n  [b,", "]"), ('a: !!str "b', '"'), ('a: &x "b', '"'), ('a:\n  &x "b: c', '"'),
            ('a:\n  !!str "b: c', '"'), ('a:\n  ? "b', '"'), ('a:\n  ? "b: c', '"'), ('a: - "b', '"'),
            # Una tabla adentro de una lista
            ('a: [{b: "c}]', '"}]'), ("a: [{b: 'c}]", "'}]"), ("a:\n- [{'}]", "'}]"), ('a: [b, {c: d}, {"}]', '"}]'),
            ("a: [{b: c # }]", "}]"), ("a: [{b: {c}]", "}}]"),
            ('a: ["b": "c]', '"]'), ('a: {"b":"c}', '"}'), ("a: [b: 'c]", "']"), ("a: [b, 'c]", "']"), ("a: [#b]", "]"),
            ('a: ["b"#c]', "]"), ("a: [b #]", "]"), ("a: [b # c]", "]"), ('a: [&x "b]', '"]'), ('a: [!t "b]', '"]'),
            ('a: [? "b]', '"]'), ("a: [b}", "]"), ("a: {b: [c}]", "}"), ("a: [b] c: 'd", "'"), ("a: [b]# 'c", "'"),
            # Unos dos puntos que empiezan una palabra: el texto se abre después
            ('a: [:"b, "c]', '"]'), ("a: [:'b, 'c]", "']"), ('a: [b, :"c, "d]', '"]'), ('a: {:"b, "c}', '"}'),
            ('a: {b: :"c, "d}', '"}'), ('a: [::"b, "c]', '"]'), ('a: {"b"::"c, "d}', '"}'), ('a:\n  - [:"b, "c]', '"]'),
            ('a: [:","]', '"]'), ('a: [b, :","]', '"]'), ('a: {b: :","}', '"}'),
            # Más listas, una adentro de otra, de las que se leen
            *((f"a:\n  {'- ' * count}{dash}{quote}b{after}", quote) for count in (9, 10, 11) for dash in ("- ", "-\t")
              for quote in "\"'" for after in ("", ": c")),
            # Lo que parece cerrar está escapado, o es de otro texto
            ('a: "b\\\\\\"', '"'), ("a: 'b''", "'"), ("a: '''", "'"), ("a: 'b' 'c", "'"), ('a: "b" "c', '"'),
            ("a: 'b\\''", "'"), ('a:\n  "b\\": "c', '"'), ("a:\n  'b'': 'c", "'"), ('a: "b" # "\nc: "d', '"'),
            # El texto de varias líneas está en un comentario, o ya terminó
            ('a:\n- # b: |\n    "c', '"'), ('a:\n  b: # |\n    "c', '"'), ('a: |\n  b\nc:\n  "d', '"'),
            ('a:\n  - |\n    b\n  - "c', '"'), ('a:\n  - b: |\n     c\n    d: "e', '"'), ('a:\n  b: |\n  c: "d', '"'),
            # Después de un guion sin nada, para js-yaml ese texto de varias líneas ya terminó
            *((f"a:\n{dash}{after}\n- {sign}\n  - {quote}c", quote) for dash in ("- -", "  -", "- - -", "-\t-", "- b:\n  -")
              for after in ("", " ", "\t", " # d", "\n# d\n") for sign in "|>" for quote in "\"'"),
        ):
            for part, ours in self.OURS.items():
                text = f"{start}\n{ours}z: z{end}\n"
                with self.subTest(part=part, text=text), self.assertRaises(NotUnderstood):
                    self.read(part, text)
                self.read(part, f"z: z{end}\n")  # esa línea sola sí se entiende: lo que esconde las nuestras es la de arriba

    def test_what_is_closed_is_understood(self):
        """Una contraseña puede tener cualquier signo."""
        for value in (
            r'"ana:pa\\s"', r'"a\"b"', r'"\\"', r'"a\\\"b"', "'it''s'", "''''", "'a''''b'", r"'a\'", '"\'"', "'\"'", '""', "''",
            "'a #b'", r'"a # \" #b"', "'a: \"b'", "it's", 'b"c', "[a, 'b, c', {d: e}]",
            "[{code: YN0060, level: discard}, {text: 'a b'}]", "{a: {b: 'c'}, d: e}", "*a",
            "{a: b c, d: [e#f, g:h], 'i j': k's}", '[a "b, c]', "[*a, {b}, []]", '{"a":"b","c":[]}', "[a: ']', ' # ']", "{a: }",
            '{a:"b, c: d}',
        ):
            for part, ours in self.OURS.items():
                for before, after in (
                    ("a: ", ""), ("a: ", " "), ("a:   ", "  # b '"), ("a:\n  b: ", ' # "'), ("a:\n  - ", ""), ("a:\n- b: ", ""),
                    ("a:\n  - - ", ""), ("a:\n  - ", ' # b: "c'), ("a:\n  --: ", ""), ("a:\n  'b # c' : ", ""),
                    ('a:\n  "b\\"c": ', ""),
                ):
                    text = f"{before}{value}{after}\n{ours}"
                    with self.subTest(part=part, text=text):
                        found = self.read(part, text)
                        for name, wanted in (line.split(": ") for line in ours.splitlines()):
                            self.assertEqual(found[name].value, wanted)
                        if "\n" not in before:
                            self.assertEqual(found["a"].value, value)

    def test_lists_inside_lists(self):
        for part in self.OURS:
            self.assertEqual(self.read(part, "a:\n  " + "- " * 9 + "b\n")["a"].value, "- " * 9 + "b")
            self.assertEqual(self.read(part, 'a:\n- - b:\n- |\n  - "c\n-  - d\n')["a"].value, '- - b:\n- |\n- "c\n-  - d')
            for more in ("- ", "-\t"):
                with self.assertRaises(NotUnderstood):
                    self.read(part, "a:\n  " + "- " * 9 + more + "b\n")
            for empty in ("-", "- ", "-\t", "- # c", "- -", "- - ", "-  -\t# c"):
                for start in ("", "  "):
                    with self.subTest(part=part, empty=empty, start=start), self.assertRaisesRegex(NotUnderstood, "línea 2"):
                        self.read(part, f"a:\n{start}{empty}\n{start}  b: c\n")
                self.assertEqual(self.read(part, f"a: |\n  {empty}\n")["a"].value, f"|\n{empty.strip()}")

    def test_line_with_only_a_tab_does_not_end_a_long_text(self):
        """Para la biblioteca yaml, la línea siguiente pierde su sangría y es una opción más."""
        for before in ("  b: |", "  - >-", "  b: |\n", "  b: |\n    c"):
            for part in self.OURS:
                with self.subTest(part=part, before=before), self.assertRaises(NotUnderstood):
                    self.read(part, f"a:\n{before}\n  \t\n  d: e\n")
        for text in ("a:\n  b: |\n    \t\n  d: e\n", "a:\n  b: |\n  \n\n  d: e\n", "a:\n  b: c\n  \t\n  d: e\n",
                     "a: |\n  b\n  \t\n", "a:\n  b: |\n    c\n  d:\te\n"):
            for part in self.OURS:
                with self.subTest(part=part, text=text):
                    self.assertEqual(list(self.read(part, text)), ["a"])

    def test_what_a_word_begins_with(self):
        """Solo se entiende lo que está en la lista: después de otro signo puede empezar un texto."""
        for word in ("b", "_b", "9", ".b", "/b", "$b", "^b", "+b", "~", "*b", "(b)", "<b", "=b", ";b", "\\b", "é", "🧶", "\xa0b",
                     "-b", "--b", "-1", "-$b", "-:b", "--", "----- b", ":b", "::1", ":8080", ":- b"):
            for text in (f"a: {word}", f"a:\n  - {word}", f"a:\n  {word}: c", f"a: [{word}, c]", f"a: {{b: {word}}}",
                         f"a: {{{word}: c}}"):
                for part in self.OURS:
                    with self.subTest(part=part, text=text):
                        self.assertEqual(list(self.read(part, text + "\n")), ["a"])
        for word in ('-"b', ':"b', "-@b", ":!b", "-%b", "?b", '?"b'):  # así deja algunos valores la biblioteca que usa pnpm 11
            for text in (f"a: {word}", f"a:\n  - {word}", f"a:\n  {word}: c"):
                for part in self.OURS:
                    with self.subTest(part=part, text=text):
                        self.assertEqual(list(self.read(part, text + "\n")), ["a"])
            for text in (f"a: [{word}, c]", f"a: {{b: {word}}}", f"a: {{{word}: c}}"):
                for part in self.OURS:
                    with self.subTest(part=part, text=text), self.assertRaises(NotUnderstood):
                        self.read(part, text + "\n")
        for word in ("%b", "@b", "`b", "|b", ">b", "!b", "&b", "? b", ": b", "]b", "}b"):
            for text in (f"a: {word}", f"a:\n  - b: {word}", f"a:\n  {word}: c", f"a: [{word}, c]", f"a: {{b: {word}}}"):
                for part in self.OURS:
                    with self.subTest(part=part, text=text), self.assertRaises(NotUnderstood):
                        self.read(part, text + "\n")

    def test_what_may_follow_in_a_list(self):
        for text in ("[]", "{}", "[ ]", "[b,]", "[[], {}]", "{b: , c: d}", "{b, c}", "{b:[c], d:{e: f}}", "{b:}", "[b: c]",
                     '{"b":"c"}', '{"b" : "c"}', "{'b':c}", "[b\t,\tc]"):
            for part in self.OURS:
                with self.subTest(part=part, text=text):
                    self.assertEqual(self.read(part, f"a: {text}\n")["a"].value, text)
        for text in ("[,]", "[b,, c]", "{: b}", "[b][c]", "[[b] c]", "[[b]: c]", "[{b: c}: d]", "[[b][c]]", "[b, : c]",
                     '["b" c]', '["b" "c"]', "[b [c]]", "{b: : c}", "[b]: c"):
            for part in self.OURS:
                with self.subTest(part=part, text=text), self.assertRaises(NotUnderstood):
                    self.read(part, f"a: {text}\n")

    def test_long_texts_are_understood(self):
        """Lo que va debajo de | o > es texto, aunque tenga comillas sin cerrar."""
        for text in (
            'a: |\n  "b\n  [c\n', "a: |-\n  it's\n\n    'b\n  c\n", 'a: >-\n  "b\n   {c\n', 'a: >\n  # b\n  "c\n',
            'a: |+\n  "b\n\n', 'a: |2-\n   "b\n  "c\n', 'a: >-1\n   "b\n  "c\n', "a: |1\n 'b\n",
            'a:\n  - |-\n    "b\n    - "c\n  - d\n', 'a:\n  - b: >-\n      "c\n    d: e\n',
            'a:\n  b: |\n      "c\n      ? "d\n  e: f\n', "a:\n- |\n 'b\n- c\n", 'a: | # "b\n  "c\n', 'a:\n  - - |\n      "b\n',
            'a:\n  "b # c": |\n    "d\n',
        ):
            for part, ours in self.OURS.items():
                with self.subTest(part=part, text=text):
                    self.assertEqual(self.read(part, text + ours)[ours.split(":")[0]].value, "10080")

    def test_what_pnpm_writes_is_understood(self):
        """Así lo deja js-yaml, que es con lo que pnpm guarda su configuración."""
        found = self.read("pnpm", r"""storeDir: /Users/ana/Mi Mac/store
httpsProxy: 'http://ana:pa#s''s@proxy.example:80'
noProxy: "a\eb"
userAgent: >-
  "pnpm" con un texto que pasa de ochenta letras, y por eso js-yaml lo dobla en
  varias líneas: {esto [tampoco
nodeOptions: |-
  --require 'x
    # y
  "z
'@company:registry': https://npm.example/
'//npm.example/:_authToken': '*a: b #c'
minimumReleaseAge: 10080
minimumReleaseAgeExclude:
  - '@company/*'
  - left-pad
allowBuilds:
  esbuild: true
  'core-js@3 || 4': false
packageExtensions:
  foo@1:
    dependencies:
      bar: '*'
      baz: '>=1 "2"'
list:
  - a: 1
    b: |-
      "c
      d
  - - e
    - 'f'
patchedDependencies: {}
publicHoistPattern: []
updateNotifier: false
""")
        self.assertEqual({name: entry.value for name, entry in found.items() if "\n" not in entry.value}, {
            "storeDir": "/Users/ana/Mi Mac/store", "httpsProxy": "'http://ana:pa#s''s@proxy.example:80'", "noProxy": r'"a\eb"',
            "@company:registry": "https://npm.example/", "//npm.example/:_authToken": "'*a: b #c'",
            "minimumReleaseAge": "10080", "patchedDependencies": "{}", "publicHoistPattern": "[]", "updateNotifier": "false"})
        self.assertEqual(found["minimumReleaseAgeExclude"].value, "- '@company/*'\n- left-pad")
        self.assertEqual(pairs_in(found["allowBuilds"].value, "pnpm"), {"esbuild": "true", "core-js@3 || 4": "false"})

    def test_start_of_the_document_is_not_part_of_a_name(self):
        """js-yaml no le pide un espacio después: ahí la opción es «a»."""
        for text in ("---a: 1\n", "\n---npmPreapprovedPackages: ['*']\n", "--- a: 1\n"):
            for part in self.OURS:
                with self.subTest(part=part, text=text), self.assertRaises(NotUnderstood):
                    self.read(part, text)
        self.assertEqual(list(self.read("yarn", "---\n--a: 1\n")), ["--a"])

    def test_only_the_quotes_around_a_name_are_not_part_of_it(self):
        for name in ("a", "a'", "'a", "''a''"):
            self.assertEqual(list(self.read("pnpm", f'"{name}": 1\n')), [name])
        self.assertEqual(list(self.read("pnpm", "'a\"': 1\n")), ['a"'])

    def test_long_text_takes_time_in_proportion(self):
        size = 200_000
        start = time.process_time()
        for text in (
            '"' + "\\\\" * size, '"' + "\\\\" * size + '"', "'" * size, "'" + "''" * size + "'", '"' * size, "- " * size + '"',
            "b" + " " * size + ": |", "b #" * size, "b: " * size, '"b"' + " " * size + "c", "[" + "{a: b}, " * size + "]",
            "|\n" + "  '\n" * size, "|\n" + "\n".join(" " * each + "'" for each in range(1000, 0, -1)),
        ):
            for part in self.OURS:
                for before in ("a: ", "a:\n  "):
                    try:
                        self.read(part, before + text)
                    except NotUnderstood:
                        pass
        self.assertLess(time.process_time() - start, 8)


class YarnTest(unittest.TestCase):
    """~/.yarnrc.yml, que tiene dos opciones nuestras."""

    GATE, SCRIPTS = "npmMinimalAgeGate", "enableScripts"

    def read(self, text):
        return parse("yarn", Document(text.encode()))

    def test_both_options_and_their_place(self):
        document = Document(b"---\n# x\nnpmMinimalAgeGate : 10080 # y\nenableScripts: false #x\nnodeLinker: node-modules\n")
        found = parse("yarn", document).found
        self.assertEqual({name: entry.value for name, entry in found.items()},
                         {self.GATE: "10080", self.SCRIPTS: "false", "nodeLinker": "node-modules"})
        document.replace(found[self.GATE].place, "1")
        document.replace(found[self.SCRIPTS].place, "true")
        self.assertEqual(
            document.content(), b"---\n# x\nnpmMinimalAgeGate : 1 # y\nenableScripts: true #x\nnodeLinker: node-modules\n")
        self.assertIsNone(found["nodeLinker"].place)

    def test_what_is_enough_and_what_is_weaker(self):
        gate, scripts = settings("yarn")
        for setting, enough, weaker, unknown in (
            (gate, ("10080", "10081"), ("10079", "0"), ("7d", "1w", "10080#x", "'10080'", "1e9", "-1", "", "${X}")),
            (scripts, ("false",), ("true",), ("False", "0", "1", "", "false#x", "'false'", "${X}")),
        ):
            for values, wanted in ((enough, (True, False)), (weaker, (False, True)), (unknown, (False, False))):
                for value in values:
                    self.assertEqual((setting.is_enough(value), setting.is_weaker(value)), wanted, (setting.name, value))

    def test_our_options_are_each_one_line_and_once(self):
        for name in (self.GATE, self.SCRIPTS):
            for text in (f"{name}: 1\n{name}: 1\n", f"'{name}': 1\n", f'"{name}": 1\n', f"{name}: 1\n  2\n",
                         f"{name}:\n  value: 1\n", f"{name}:\n- 1\n"):
                with self.subTest(text=text), self.assertRaises(NotUnderstood):
                    self.read(text)
        for text in ("npm-minimal-age-gate: 0\nnpmMinimalAgeGate: 10080\n", "enableScripts: false\nenable-scripts: true\n"):
            with self.subTest(text=text), self.assertRaises(NotUnderstood):
                self.read(text)

    def test_option_with_another_spelling(self):
        """yarn no la conoce, y se confundiría con la de verdad: ni la instalación ni npm-guard pueden tomarla por ella."""
        for name in ("npm-minimal-age-gate", "NpmMinimalAgeGate", "npm_minimal_age_gate", "npmminimalagegate", "enable-scripts",
                     "EnableScripts", "npm-preapproved-packages", "npm-registry-server", "npm-scopes", "yarn-path", "Plugins",
                     "ignore-path", "default-protocol", "GlobalFolder", "enable-strict-ssl", "http-proxy", "https-proxy",
                     "network-settings", "https-ca-file-path", "ca-file-path", "https-cert-file-path", "HttpsKeyFilePath",
                     "unsafe-http-whitelist"):
            for text in (f"{name}: 1\n", f"'{name}': 1\n", f"nodeLinker: pnp\n{name}:\n  a: 1\n"):
                with self.subTest(text=text), self.assertRaisesRegex(NotUnderstood, "línea"):
                    self.read(text)
            for text in (f"npmScopes:\n  empresa:\n    {name}: 1\n", f"npmScopes: {{empresa: {{'{name}': 1}}}}\n"):
                with self.subTest(text=text), self.assertRaises(NotUnderstood):
                    self.read(text)
            self.read(f"packageExtensions:\n  x:\n    dependencies:\n      {name}: 1\n")  # ahí es el nombre de un paquete
            self.assertIn(name, parse("pnpm", Document(f"{name}: 1\n".encode())).found)
        for name in ("npmMinimalAgeGates", "x-enable-scripts", "--enable", "node-linker"):
            self.assertIn(name, self.read(f"{name}: 1\n").found)

    def test_name_that_only_npm_guard_uses(self):
        """Así quedan adentro de npm-guard las opciones de un scope, las que están en otra y los elementos de una lista."""
        for name in ("@empresa:registry", "@empresa:npmMinimalAgeGate", "@empresa:npm-minimal-age-gate", "@empresa",
                     "a:registry", "plugins.-.path", "npmMinimalAgeGate.x", "npmScopes.empresa.npmRegistryServer", "-"):
            for text in (f"'{name}': 1\n", f'"{name}": 1\n', f"nodeLinker: pnp\n'{name}':\n  a: 1\n"):
                with self.subTest(text=text), self.assertRaisesRegex(NotUnderstood, "línea"):
                    self.read(text)
            self.read(f"packageExtensions:\n  '{name}':\n    a: 1\n")
        for text in ("npmScopes:\n  empresa:\n    registry: https://a.com\n", "npmScopes: {empresa: {registry: x}}\n",
                     "npmScopes: {empresa: {'registry':x}}\n", "npmScopes: {empresa: {registry:[x]}}\n",
                     "npmScopes:\n  empresa:\n    registry:\n",
                     "npmScopes:\n  '-':\n    npmMinimalAgeGate: 1\n",
                     "npmScopes: {'empresa:registry': {npmRegistryServer: x}}\n",
                     "npmScopes:\n  'empresa:npm-minimal-age-gate':\n    npmAlwaysAuth: true\n"):
            with self.subTest(text=text), self.assertRaises(NotUnderstood):
                self.read(text)
        for text in ("npmScopes:\n  registry-x:\n    npmRegistryServer: http://registry:4873\n",
                     "npmScopes: {empresa: {npmRegistryServer: 'http://registry', npmAlwaysAuth: true}}\n",
                     "registry: x\n", "--install.registry: x\n", "'--@empresa:registry': x\n",
                     "npmRegistries:\n  //npm.example:\n    npmAuthToken: x\n"):
            with self.subTest(text=text):
                self.read(text)

    def test_comments_and_names_of_the_scopes_do_not_count(self):
        """Un comentario no dice nada, y un scope se puede llamar como una opción: con eso, el archivo es uno normal."""
        inner = "npmRegistryServer: https://a.com"
        for text in (f"npmScopes:\n  empresa:\n    {inner} # registry: el de la empresa\n",
                     f"npmScopes:\n  empresa: # registry: Verdaccio\n    {inner}\n",
                     f"npmScopes: # registry: x\n  a:\n    {inner}\n",
                     f"npmScopes: {{a: {{{inner}}}}} # registry: x\n", f"npmScopes:\n  a: {{{inner}}} #registry: x\n",
                     f"npmScopes:\n  registry:\n    {inner}\n", f"npmScopes:\n  'registry':\n    {inner}\n  a:\n    {inner}\n",
                     f"npmScopes:\n    a:\n        {inner}\n    registry: {{{inner}}}\n"):
            with self.subTest(text=text):
                self.assertIn("npmScopes", self.read(text).found)
        for text in ("npmScopes:\n  registry:\n    registry: x\n", "npmScopes:\n  registry: {registry: x}\n",
                     "npmScopes:\n  a:\n    b: '#'\n    registry: x\n", "npmScopes:\n  a:\n    registry: x # y\n",
                     "npmScopes:\n  - registry: x\n", "npmScopes:\n  'a!': {registry: x}\n",
                     "npmScopes:\n  a:\n    - registry: x\n",
                     "npmScopes:\n  a: {b: 'x # y', registry: x}\n", "npmScopes:\n  a:\n    b: x#y\n    registry: x\n",
                     "npmScopes:\n  npm-minimal-age-gate:\n    a: x\n", "npmScopes:\n  a:\n    b: |\n      registry: x\n"):
            with self.subTest(text=text), self.assertRaises(NotUnderstood):
                self.read(text)

    def test_options_of_yarn_say_nothing_in_the_file_of_pnpm(self):
        layout = parse("pnpm", Document(b"'enableScripts': 1\nnpmMinimalAgeGate:\n  x: 1\nminimumReleaseAge: 5\n"))
        self.assertEqual(layout.found["minimumReleaseAge"].value, "5")
        self.assertEqual(self.read("'minimumReleaseAge': 1\nminimumReleaseAge: 2\n").found["minimumReleaseAge"].value, "1\n2")

    def test_usual_files_are_understood(self):
        text = """# lo mío
nodeLinker: node-modules
compressionLevel: 0
npmScopes:
  empresa:
    npmRegistryServer: "https://npm.example"
    npmAuthToken: "${NPM_TOKEN-}"
    npmMinimalAgeGate: 0
npmRegistries:
  "https://npm.example":
    npmAuthToken: ${NPM_TOKEN}
  //registry.example:
    npmAuthIdent: a:b
packageExtensions:
  "foo@*":
    dependencies: {bar: "*", "@x/y": 1}
  'baz@1': # así
    peerDependenciesMeta:
      react: { optional: true }
plugins:
  - path: .yarn/plugins/x.cjs
    spec: "@yarnpkg/plugin-x"
  - "./y.cjs"
supportedArchitectures:
  os: [darwin, 'linux']
  cpu: []
logFilters:
- code: YN0060
  level: discard
initScope: it's
changesetIgnorePatterns:
  - "**/*.md"
"""
        for whole in (text, text.replace("\n", "\r\n"), text.rstrip("\n"), "---\n" + text):
            self.assertNotIn(self.GATE, self.read(whole).found)

    def test_file_that_yarn_reads_with_its_old_grammar(self):
        """Con ese comentario, yarn no lo lee como YAML: puede entender otra cosa."""
        for head in ("# yarn lockfile v1\n", "#\tYARN  lockfile v1\r\n", "# x\n#\n# yarn lockfile v1\n",
                     "#x\r\n# yarn lockfile v1\n"):
            with self.subTest(head=head), self.assertRaises(NotUnderstood):
                self.read(head + f"{self.GATE}: 10080\n")
        for head in ("", "# yarn lockfile v2\n", "# yarn lockfile v1 x\n", "#yarn lockfile v1\n", " # yarn lockfile v1\n",
                     "\n# yarn lockfile v1\n",
                     "x: 1\n# yarn lockfile v1\n"):
            with self.subTest(head=head):
                self.assertEqual(self.read(head + f"{self.GATE}: 10080\n").found[self.GATE].value, "10080")
        self.assertEqual(parse("pnpm", Document(b"# yarn lockfile v1\nx: 1\n")).found["x"].value, "1")

    def test_our_values_may_have_quotes(self):
        """Para yarn todo es texto: con comillas es lo mismo. Para pnpm no: un texto no es un número."""
        for value, wanted in (
            ("'10080'", "10080"), ('"10080"', "10080"), ("'1' # x", "1"), ("''", ""), (r'"1008\x30"', r"1008\x30"),
            ("'10080''", None), ('"10080', None), ("' 10080'", " 10080"), ("'\"10080\"'", '"10080"'),
        ):
            with self.subTest(value=value):
                try:
                    entry = self.read(f"{self.GATE}: {value}\n").found[self.GATE]
                except NotUnderstood:
                    self.assertIsNone(wanted)
                else:
                    self.assertEqual(entry.value, wanted)
                    self.assertEqual(settings("yarn")[0].is_enough(entry.value), wanted == "10080")
        document = Document(b"enableScripts: 'true' # x\nnpmMinimalAgeGate: \"60\"\n")
        found = parse("yarn", document).found
        document.replace(found[self.SCRIPTS].place, "false")
        document.replace(found[self.GATE].place, "10080")
        self.assertEqual(document.content(), b"enableScripts: 'false' # x\nnpmMinimalAgeGate: \"10080\"\n")
        found = parse("pnpm", Document(b"minimumReleaseAge: '10080'\n")).found
        self.assertFalse(settings("pnpm")[0].is_enough(found["minimumReleaseAge"].value))

    def test_who_does_not_wait(self):
        name = "npmPreapprovedPackages"
        for value in (
            "", " []", " [ a ]", " ['@types/*',]", " [left-pad, '@company/*', \"x@1\"]", "\n- left-pad", "\n- '@company/*@^1'",
            "\n- lodash.*\n- react-*", "\n  - '@company/*'\n  - left-pad # nota\n  # otra\n  - \"react@^19.0.0 || ^18\"",
        ):
            with self.subTest(value=value):
                self.assertFalse(approves_everyone(self.read(f"{name}:{value}\n")))
        for value in (
            " ['*']", "\n- '*'", '\n  - "**"', " ['@*/*']", " ['*/*']", " ['*@^1']", " ['*@npm:^1']", " ['{*,x}']", " ['!x']",
            " ['?*']", " ['[a-z]*']", " ['+(*)']", " ['*-*']", " ['']", " [' *']", " ['*', x]", " [x, '*']", "\n- x\n- '*'",
            " '*'", " x", " *x", " &x [a]", "\n- *", "\n- @company/*", "\n- ${X}", " ['${X-*}']", "\n- a: b", "\n- [a]",
            " {a: b}", "\n  value: ['*']\n  onConflict: reset", "\n- a\n  b", " ['\\x2a']", " [a b]", " [a,, b]", " |\n  - a",
            "\n- x # y\n- '*' # z", " ['x/y/*']", " [{a: b}]", " [a, {b}]", "\n- {a: b}",
        ):
            with self.subTest(value=value):
                try:
                    self.assertTrue(approves_everyone(self.read(f"{name}:{value}\n")))
                except NotUnderstood:
                    pass  # también se dice
        for text, wanted in ((f"{name}: [a]\n{name}: [b]\n", True), (f"'{name}': ['*']\n", True),
                             (f"x:\n  {name}: ['*']\n", False), ("", False)):
            self.assertEqual(approves_everyone(self.read(text)), wanted, text)

    def test_long_text_takes_time_in_proportion(self):
        size = 200_000
        start = time.process_time()
        for text in (" " + '"' * size, " " * size + '"', "\n  b" + " " * size + '"', "\n  - " + "- " * size,
                     "\n  'b'" + " " * size + "x", " {b" + " " * size + '"}', " [" + "b, " * size + "]",
                     " [b" + " " * size + "c]", " '" + "x" * size, "\n" + "- '*'\n" * size, " b" + ": c" * size, " [" * size,
                     "\n- '" + "a@" * size + "'"):
            try:
                approves_everyone(self.read("npmPreapprovedPackages:" + text))
            except NotUnderstood:
                pass
        self.assertLess(time.process_time() - start, 5)


class YarnrcTest(unittest.TestCase):
    """.yarnrc, el de yarn 1."""

    def read(self, text):
        return {name: entry.value for name, entry in parse("yarnrc", Document(text.encode())).found.items()}

    def test_what_yarn_writes(self):
        self.assertEqual(self.read(
            "# THIS IS AN AUTOGENERATED FILE. DO NOT EDIT THIS FILE DIRECTLY.\n# yarn lockfile v1\n\n\n"
            '"@empresa:registry" "https://npm.example/"\nlastUpdateCheck 1566932340466\nregistry "https://registry.example"\n'
            'yarn-path ".yarn/releases/yarn-1.22.19.cjs"\n'),
            {"@empresa:registry": "https://npm.example/", "lastUpdateCheck": "1566932340466",
             "registry": "https://registry.example",
             "yarn-path": ".yarn/releases/yarn-1.22.19.cjs"})

    def test_shapes_that_are_understood(self):
        for text, wanted in (
            ("a b", {"a": "b"}), ("a: b\n", {"a": "b"}), ("a:b\n", {"a": "b"}), ('"a" "b"\n', {"a": "b"}),
            ('"a": "b" # c\n', {"a": "b"}),
            ("a true\nb false\n", {"a": "true", "b": "false"}), ('a "true"\nb "1"\n', {"a": '"true"', "b": '"1"'}),
            ("a 12\n", {"a": "12"}),
            ('"--install.prefer-offline" true\n', {"--install.prefer-offline": "true"}),
            ("--offline true\n", {"--offline": "true"}),
            ('a ""\n', {"a": ""}), ("a b\na c\n", {"a": "c"}), ("a  b\r\nc d\r\n", {"a": "b", "c": "d"}), ("", {}),
            ("\n\n# x\n", {}),
            ("yarn-path ./x/y-1.2.cjs\n", {"yarn-path": "./x/y-1.2.cjs"}), ('a "x y, z: #1"\n', {"a": "x y, z: #1"}),
            ('env:\n  A "b"\n  "C" d\n\nx y\n', {"env": None, "env.A": "b", "env.C": "d", "x": "y"}),
            ("env:\n  A b\n  # c\n  C d\nx y\n", {"env": None, "env.A": "b", "env.C": "d", "x": "y"}),
            ("a:", {"a": None}), ("a:\nb c\n", {"a": None, "b": "c"}), ("a: # x\n  b c\n  b d\n", {"a": None, "a.b": "d"}),
            ("\ufeffa b\n", {"a": "b"}),
        ):
            with self.subTest(text=text):
                self.assertEqual(self.read(text), wanted)

    def test_shapes_that_are_not(self):
        """En las que yarn entiende otra cosa, o deja de leer sin decir nada, no vale adivinar."""
        for text in (
            "a", "a:\na b\n", "a b\na:\n", "a:\n  b c\na:\n  d e\n", "a https://x.com\n", "@a:registry b\n", "a 'b'\n",
            "'a' b\n", 'a "b\n', 'a "b\\x41"\n', "a b c\n", "a b, c d\n", "a, b c\n",
            "a\tb\n", "\ta b\n", " a b\n", "  a b\n", "a b\n  c d\n", "a:\n    b c\n", "a:\n  b:\n    c d\n",
            "a:\n  b c\n\n  d e\n",
            "a:\n  b c\n# x\n  d e\n", "a:\n  b c\n   d e\n", "a truex\n", "truex b\n", "true b\n", "a 12x\n", "1 b\n",
            "a = b\n", "a=b\n", "a b#c\n", "a <b\n",
            "<<<<<<< HEAD\na b\n=======\na c\n>>>>>>> x\n", "a \"b\x1b[1m\"\n", "a b\x85\n", "a: b: c\n", "- a b\n",
            "  \na b\n", "a b \\\n", '"" b\n', '"a"b c\n',
            "a\0 b\n", "a b\rc d\n", "a \ufeffb\n",
        ):
            with self.subTest(text=text), self.assertRaises(NotUnderstood):
                self.read(text)

    def test_long_text_takes_time_in_proportion(self):
        size = 200_000
        start = time.process_time()
        for text in ("a " + " " * size + "'", '"' * size, 'a "' + "x" * size, "a" * size, "a:" * size, "a b\n" * size,
                     "a:\n" + "  b c\n" * size, "# " * size):
            try:
                self.read(text)
            except NotUnderstood:
                pass
        self.assertLess(time.process_time() - start, 5)


if __name__ == "__main__":
    unittest.main()
