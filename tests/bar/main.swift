// Pruebas de lo que la app hace sin pantalla: Model.swift, LogRows.swift, Overview.swift, Sections.swift,
// Recommendations.swift, Browsers.swift, Notices.swift, Commands.swift, WatchList.swift y Monitor.swift. También de
// Icon.swift, que aquí dibuja en la memoria.
//
// tests/test_bar.zsh las compila una sola vez y corre cada grupo por separado:
//
//   bar-tests GRUPO [CARPETA]   CARPETA es una Mac simulada con mac-code-guard «instalado»

import AppKit

setvbuf(stdout, nil, _IONBF, 0)  // si una falla, lo que dijo antes no se pierde

func same<Value: Equatable>(_ found: Value, _ expected: Value, _ what: String = "", line: UInt = #line) {
  if found != expected { print("línea \(line): \(what)\nHay: \(found)\nSe esperaba: \(expected)") }
  precondition(found == expected, line: line)
}

let folder = CommandLine.arguments.count > 2 ? CommandLine.arguments[2] : ""
let now = Date(timeIntervalSince1970: 1_800_000_000)

/// Como las escribe events.py, que no entiende la Z.
func iso(_ date: Date) -> String { date.ISO8601Format().replacingOccurrences(of: "Z", with: "+00:00") }
func iso(_ secondsAgo: Double = 0) -> String { iso(now.addingTimeInterval(-secondsAgo)) }

func json(_ value: Any) -> Data { try! JSONSerialization.data(withJSONObject: value) }

/// Un evento como los de events.py. `changes` reemplaza campos.
func event(_ id: String, ago: Double = 0, _ changes: [String: Any] = [:]) -> [String: Any] {
  let base: [String: Any] = [
    "id": id, "ts": iso(ago), "level": "alerta", "section": 2, "title": "Título \(id)", "detail": "Detalle \(id)",
    "action": "Acción \(id)", "key": "aaaaaaaaaaaaaaaa", "state": "open", "count": NSNull(), "until": NSNull(),
  ]
  return base.merging(changes) { $1 }
}

/// Una entrada de open.json. La clave sale del número.
func entry(_ number: Int, ago: Double = 0, _ changes: [String: Any] = [:]) -> (String, [String: Any]) {
  let key = String(format: "%016x", number)
  let digest = String(format: "%016x", number + 1000)
  let extra: [String: Any] = ["key": key, "code": "x", "digest": digest, "reviewed": false]
  return (key, event("e\(number)", ago: ago, extra.merging(changes) { $1 }))
}

func openList(_ entries: (String, [String: Any])...) -> OpenList {
  parseOpen(.data(json(Dictionary(uniqueKeysWithValues: entries))))
}

func log(_ events: [String: Any]...) -> Data {
  Data(events.flatMap { json($0) + Data("\n".utf8) })
}

func status(_ state: String = "ok", ago: Double = 0, _ changes: [String: Any] = [:]) -> GuardStatus? {
  let base: [String: Any] = [
    "state": state, "ts": iso(ago), "full_ts": iso(ago), "message": "x", "unreviewed": 0, "fda": true,
    "version": "1.0.0", "incomplete": false, "unchecked": [Int](),
  ]
  return parseStatus(.data(json(base.merging(changes) { $1 })))
}

/// Lo que dejó la versión 1.0.0, que no tenía `unchecked`.
let before110 = parseStatus(.data(json([
  "state": "ok", "ts": iso(), "full_ts": iso(), "message": "Todo limpio", "unreviewed": 0, "fda": true,
  "version": "1.0.0", "incomplete": false,
])))

/// Con nada por revisar y una parte sin mirar.
let unseen = "Nada nuevo: hay partes que no se pudieron revisar"
let notRecent = "Nada nuevo: falta una revisión completa reciente"

func ids(_ events: [GuardEvent]) -> [String] { events.map(\.id) }

func inside(_ text: String, _ parts: String..., line: UInt = #line) {
  for part in parts where !text.contains(part) {
    print("línea \(line): falta «\(part)» en: \(text)")
    preconditionFailure(line: line)
  }
}

// --- El registro ---

func testLog() {
  let good = log(event("viejo", ago: 50), event("nuevo", ago: 10), event("medio", ago: 30), event("igual", ago: 30))
  same(ids(parseEvents(good)), ["nuevo", "igual", "medio", "viejo"], "lo más nuevo arriba")

  let bad: [[String: Any]] = [
    event("x", ["ts": "ayer"]), event("x", ["ts": NSNull()]), event("x", ["level": "otro"]), event("x", ["title": 3]),
    event("x", ["state": "rara"]), event("x", ["section": "2"]), event("", [:]),
    event("x", ["detail": String(repeating: "á", count: 4001)]), event(String(repeating: "x", count: 65)),
  ]
  var data = Data("basura\n{\"id\": \"cortado\n\n[]\nnull\n".utf8) + Data([0xff, 0xfe, 0x0a])
  data += Data(String(repeating: "[", count: 100_000).utf8) + Data("\n{\"id\": \"x\", \"section\": 9".utf8)
  data += Data(String(repeating: "9", count: 100_000).utf8) + Data("}\n".utf8)
  for item in bad { data += log(item) }
  data += good
  data += json(event("a-medio-escribir")).dropLast(9)
  same(ids(parseEvents(data)), ["nuevo", "igual", "medio", "viejo"], "ignora lo dañado")
  same(ids(parseEvents(Data())), [])

  let largest = parseEvents(log(event("x", ["detail": String(repeating: "á", count: 4000)])))
  same(largest.first?.detail?.count, 4000)

  // El grupo de revisiones limpias va donde terminó, no donde empezó.
  let clean = event("limpio", ago: 5000, [
    "level": "limpio", "title": "22 revisiones completas desde las 07:00", "section": NSNull(), "detail": NSNull(),
    "action": NSNull(), "key": NSNull(), "state": "point", "count": 22, "until": iso(20),
  ])
  let sorted = parseEvents(log(clean, event("viejo", ago: 50), event("nuevo", ago: 10)))
  same(ids(sorted), ["nuevo", "limpio", "viejo"])
  same(sorted[1].heading, "Todo limpio: 22 revisiones completas desde las 07:00")
  same(sorted[1].place, "Revisión completa")

  // Con el identificador repetido queda el último que se escribió: la tabla necesita uno por fila.
  let twice = parseEvents(log(event("a", ago: 9, ["title": "primero"]), event("a", ago: 9, ["title": "segundo"])))
  same(twice.map(\.title), ["segundo"])

  let many = Data((0..<6000).flatMap { json(event("e\($0)", ago: Double(6000 - $0))) + Data("\n".utf8) })
  let recent = parseEvents(many)
  same([recent.count, maxEvents], [5000, 5000])
  same(recent.first?.id, "e5999", "se quedan los más nuevos")
}

func testHostileText() {
  same(visible("a\u{202e}b\u{0}c\u{1b}[31m\u{200b}d\u{2028}e"), "a?b?c?[31m?d?e")
  same(visible("ñandú «x» 日本 😀\tuno\ndos\u{a0}tres"), "ñandú «x» 日本 😀\tuno\ndos\u{a0}tres")
  same(oneLine("  uno\n\n dos\t tres ", 80), "uno dos tres")
  same(oneLine("abcdef", 4), "abc…")
  // Una letra con miles de tildes cuenta como una sola, y taparía lo que tiene alrededor.
  let tall = oneLine("a" + String(repeating: "\u{301}", count: 3999) + "bcdef", 4)
  same([tall.count, tall.unicodeScalars.count], [4, 11])
  same(tall.hasSuffix("bc…"), true)
  same(oneLine("n\u{303}u 👍🏽 ❤️", 9), "n\u{303}u 👍🏽 ❤️")
  let shown = parseEvents(log(event("x", ["title": "<b>a</b> **b** \u{202e}[c](https://x.com)", "detail": "\u{7}"])))[0]
  same(shown.title, "<b>a</b> **b** ?[c](https://x.com)")
  same(shown.detail, "?")
  let open = openList(entry(1, ["title": "a\u{202e}b", "code": "\u{1b}"]))
  same(open.entries.values.first?.event.title, "a?b")
  same(parseUpdate(.data(json(["version": "1.1.0", "summary": "a\u{202e}b", "error": NSNull()]))).summary, "a?b")
  let heavy = parseUpdate(.data(json(["summary": "a" + String(repeating: "\u{301}", count: 9000)]))).summary
  same(heavy?.unicodeScalars.count, 4000)
}

// --- Filtros ---

func testFilters() {
  let levels = ["alerta", "aviso", "cambio", "info", "limpio", "actualizacion"]
  let found = groupEvents(parseEvents(Data(levels.enumerated().flatMap { index, level in
    log(event(level, ago: Double(index), ["level": level, "key": level]))
  })))
  func ids(_ filter: LogFilter) -> [String] { filterRows(found, filter, openList(), query: "").map(\.id) }
  same(ids(.all), levels)
  same(ids(.alerts), ["alerta"])
  same(ids(.warnings), ["aviso"])
  same(ids(.changes), ["cambio"])
  same(ids(.info), ["info", "limpio", "actualizacion"])
  same(LogFilter.allCases.map { $0.label(count: 2) }, ["Todo", "Alertas 2", "Avisos 2", "Cambios 2", "Información"])
  same(LogFilter.allCases.map { $0.label(count: 0) }, ["Todo", "Alertas", "Avisos", "Cambios", "Información"])
}

func testSearch() {
  let found = groupEvents(parseEvents(log(
    event("a", ago: 1, ["title": "Chrome se abrió con DEPURACIÓN remota", "detail": "x", "section": 2, "key": "a"]),
    event("b", ago: 2, ["title": "y", "detail": "--remote-debugging-port=9222", "section": 12, "key": "b"]),
    event("c", ago: 3, [
      "title": "z", "detail": NSNull(), "action": "Mira el Ñandú", "section": 4, "level": "aviso", "key": "c",
    ]))))
  func search(_ query: String, _ filter: LogFilter = .all) -> [String] {
    filterRows(found, filter, openList(), query: query).map(\.id)
  }
  same(search("depuracion"), ["a"], "sin tildes ni mayúsculas")
  same(search("ABRIÓ"), ["a"])
  same(search("  9222 "), ["b"], "también el detalle")
  same(search("nandu"), ["c"], "y qué hacer")
  same(search("procesos"), ["a"], "y la sección")
  same(search("aviso"), ["c"], "y el tipo")
  same(search("aviso", .alerts), [])
  same(search("no está"), [])
  same(search(".*"), [], "no es un patrón")
}

// --- Las filas del registro ---

/// Una hora de esta Mac, en diciembre de 2026. `noon` es el «ahora» de estas pruebas.
func local(_ day: Int, _ hour: Int, _ minute: Int = 0, _ second: Int = 0) -> Date {
  Calendar.current.date(from: DateComponents(
    year: 2026, month: 12, day: day, hour: hour, minute: minute, second: second))!
}
let noon = local(25, 12)

/// Un evento a esa hora, con lo que dice events.py en cada caso.
func said(_ id: String, _ time: Date, _ changes: [String: Any] = [:]) -> [String: Any] {
  event(id, ["ts": iso(time)].merging(changes) { $1 })
}
func gone(_ id: String, _ time: Date, _ start: String = "Ya no está: ", _ changes: [String: Any] = [:]) -> [String: Any] {
  said(id, time, ["state": "resolved", "title": start + "Título", "action": NSNull()].merging(changes) { $1 })
}
func note(_ id: String, _ time: Date, _ title: String = "Marcado como revisado", _ changes: [String: Any] = [:])
  -> [String: Any] {
  said(id, time, ["level": "info", "state": "point", "title": title, "detail": "Título", "action": NSNull()]
    .merging(changes) { $1 })
}
let unreviewed = "Ya no se ve, y nadie la revisó: ", accepted = "Ya no se avisa, porque lo aceptaste: "

/// Las filas de un registro con esos eventos, del más viejo al más nuevo.
func rows(_ events: [String: Any]...) -> [LogRow] { groupEvents(parseEvents(Data(events.flatMap { log($0) }))) }
/// Los eventos de cada fila.
func stories(_ rows: [LogRow]) -> [[String]] { rows.map { ids($0.history) } }

func testRows() {
  same(groupEvents([]), [])
  let whole = rows(
    said("a", local(24, 10)), said("b", local(24, 11), ["detail": "otro"]), note("c", local(24, 12)),
    gone("d", local(24, 13)), note("e", local(24, 14)))
  same(stories(whole), [["a", "b", "c", "d", "e"]], "también lo que se anota después del final")
  same([whole[0].id, whole[0].event.id, whole[0].end?.id], ["a", "b", "d"])
  same(whole[0].event.title, "Título b", "lo último que dijo, y no el título del final")

  // Lo que aparece después de un final es otra fila, y cada una nombra a la otra.
  let twice = rows(
    said("a", local(24, 10)), gone("b", local(24, 11)), said("c", local(24, 12)), note("d", local(24, 13)),
    gone("e", local(24, 14)), said("f", local(24, 15)))
  same(stories(twice), [["f"], ["c", "d", "e"], ["a", "b"]])
  same(twice.map(\.earlier), [local(24, 12), local(24, 10), nil])
  same(twice.map(\.later), [nil, local(24, 15), local(24, 12)])

  // Lo que ya pasó una vez: nueve avisos que salen y terminan en el mismo segundo.
  let time = local(24, 10), keys = (1...9).map { String(repeating: "\($0)", count: 16) }
  let nine = keys.map { said("a\($0)", time, ["key": $0, "level": "aviso"]) }
    + keys.map { gone("b\($0)", time, "Ya no está: ", ["key": $0, "level": "aviso"]) }
  let found = groupEvents(parseEvents(Data(nine.flatMap { log($0) })))
  same(Set(stories(found)), Set(keys.map { ["a\($0)", "b\($0)"] }))
  same(found.map { $0.end == nil }, Array(repeating: false, count: 9))

  // También la información que tiene principio y final.
  let info = ["level": "info"]
  same(stories(rows(said("a", time, info), gone("b", local(24, 11), "Ya no está: ", info))), [["a", "b"]])
}

/// Los cambios, la información suelta y lo limpio pasaron una vez: cada uno es su fila.
func testRowsApart() {
  let change = ["level": "cambio", "state": "point"], loose = ["state": "point", "key": NSNull()] as [String: Any]
  let changes = rows(
    said("a", local(24, 10), change), note("b", local(24, 11)), said("c", local(24, 12), change),
    note("d", local(24, 13)), note("e", local(24, 14)))
  same(stories(changes), [["c", "d", "e"], ["a", "b"]], "la nota va con el último cambio que ya había pasado")
  let others = ["info", "info", "limpio", "limpio", "actualizacion"].enumerated().map { index, level in
    said("\(index)", local(24, index), loose.merging(["level": level]) { $1 })
  }
  same(stories(groupEvents(parseEvents(Data(others.flatMap { log($0) })))), [["4"], ["3"], ["2"], ["1"], ["0"]])

  // Algo que empieza después de un cambio de la misma clave no es ese cambio.
  same(stories(rows(said("a", local(24, 10), change), said("b", local(24, 11)), gone("c", local(24, 12)))),
    [["b", "c"], ["a"]])
  same(stories(rows(said("a", local(24, 10), change), gone("b", local(24, 11)))), [["b"], ["a"]])
  // Otra clave es otro hallazgo.
  same(stories(rows(said("a", local(24, 10)), gone("b", local(24, 11), "Ya no está: ", ["key": "bbbbbbbbbbbbbbbb"]))),
    [["b"], ["a"]])
}

/// El registro se borra y se recorta: puede faltar el comienzo de cualquier historia.
func testCutLog() {
  let alone = rows(gone("a", local(24, 10)), note("b", local(24, 11)), said("c", local(24, 12)))
  same(stories(alone), [["c"], ["a", "b"]], "un final sin principio es su propia fila")
  same([alone[1].event.title, alone[1].end?.id], ["Ya no está: Título", "a"], "como lo dice events.py")
  same([alone[0].earlier, alone[1].later], [nil, local(24, 12)], "no se sabe cuándo había aparecido")
  same(secondLine(alone[1], now: noon), nil, "ya lo dice el título")
  same(stories(rows(gone("a", local(24, 10)), gone("b", local(24, 11)))), [["b"], ["a"]])

  // Una nota de algo que se borró no empieza nada.
  let lost = rows(note("a", local(24, 10)), note("b", local(24, 11)), gone("c", local(24, 12)), said("d", local(24, 13)))
  same(stories(lost), [["d"], ["c"], ["b"], ["a"]])
  same(lost.map(\.earlier), [nil, nil, nil, nil])

  // Cortado en cualquier lugar, están todos los eventos que quedan y ninguno dos veces.
  let all = [
    said("a", local(24, 1)), said("b", local(24, 2), ["key": "b"]), note("c", local(24, 3)), gone("d", local(24, 4)),
    note("e", local(24, 5), "Aceptado al instalar", ["key": "b"]), said("f", local(24, 6)),
    gone("g", local(24, 7), accepted, ["key": "b"]), note("h", local(24, 8)), gone("i", local(24, 9)),
  ].map { log($0) }
  for start in all.indices {
    let events = parseEvents(Data(all[start...].joined()) + Data("{\"id\": \"a me".utf8)), found = groupEvents(events)
    same(found.flatMap { ids($0.history) }.sorted(), ids(events).sorted(), "desde el \(start)")
  }
}

/// La hora y el lugar de una fila son los de lo último que dijo mientras se veía.
func testRowOrder() {
  let other = ["key": "bbbbbbbbbbbbbbbb"]
  let still = rows(
    said("a", local(24, 10)), said("b", local(24, 11), other), note("c", local(24, 12)), gone("d", local(24, 13)))
  same(stories(still), [["b"], ["a", "c", "d"]], "revisarla o que termine no la mueve")
  let moved = rows(said("a", local(24, 10)), said("b", local(24, 11), other), said("c", local(24, 12)))
  same(stories(moved), [["a", "c"], ["b"]], "que cambie, sí")
  let clean = ["level": "limpio", "state": "point", "key": NSNull(), "until": iso(local(24, 12))] as [String: Any]
  same(stories(rows(said("a", local(24, 11)), said("b", local(24, 9), clean))), [["b"], ["a"]])

  // En el mismo segundo manda el orden en que se escribieron, también si uno sigue abierto.
  let same1 = entry(1, ago: 60, ["id": "a", "level": "aviso", "reviewed": true])
  let logged = parseEvents(log(
    event("a", ago: 60, ["key": same1.0, "level": "aviso"]),
    event("b", ago: 60, ["key": same1.0, "level": "info", "state": "point", "title": "Aceptado al instalar"])))
  same(stories(groupEvents(mergeEvents(logged, openList(same1)))), [["a", "b"]])
  // Lo que ya no está en el registro, porque se borró, es anterior a lo que tiene.
  same(stories(groupEvents(mergeEvents(Array(logged.prefix(1)), openList(same1)))), [["a", "b"]])
}

/// 5.000 eventos, repartidos de varias maneras. Se miden sin optimizar, así que la app tarda menos.
func testManyRows() {
  let start = parseEvents(log(event("x")))[0]
  func measure(_ what: String, _ rows: Int, _ change: (Int, inout GuardEvent) -> Void) {
    let events = (0..<5000).reversed().map { index in
      var event = start
      (event.id, event.ts) = ("e\(index)", now.addingTimeInterval(Double(index)))
      change(index, &event)
      return event
    }
    let before = ProcessInfo.processInfo.systemUptime
    let found = groupEvents(events)
    let seconds = ProcessInfo.processInfo.systemUptime - before
    print("\(what): \(found.count) filas en \(Int(seconds * 1000)) ms")
    same(found.count, rows, what)
    same(found.map(\.history.count).reduce(0, +), 5000, what)
    same(seconds < 0.2, true, "\(what): \(seconds) s")
  }
  measure("cada uno es otro", 5000) { $1.key = "k\($0)" }
  measure("aparecen y terminan", 2500) { ($1.key, $1.state) = ("k\($0 / 2)", $0 % 2 == 0 ? .open : .resolved) }
  measure("va y vuelve", 2500) { $1.state = $0 % 2 == 0 ? .open : .resolved }
  measure("cambia sin parar", 1) { $1.detail = "\($0)" }
}

func testLengths() {
  same([0, 59, 60, 119, 120, 3599, 3600, 28_800, 86_399, 86_400, 172_799, 259_200].map(length), [
    "menos de 1 min", "menos de 1 min", "1 min", "1 min", "2 min", "59 min", "1 h", "8 h", "23 h", "1 día", "1 día",
    "3 días",
  ])
}

/// Debajo del título, si ya no se ve.
func testSecondLine() {
  /// Lo que dice una fila que apareció ayer a las 21:58:04 y terminó a esa hora.
  func line(_ end: Date, _ level: String = "alerta", _ start: String = "Ya no está: ") -> String? {
    let level = ["level": level]
    return secondLine(rows(said("a", local(24, 21, 58, 4), level), gone("b", end, start, level))[0], now: noon)
  }
  same(line(local(24, 22, 0, 22)), "Ya no se ve desde las 22:00 (duró 2 min)")
  same(line(local(24, 22, 0, 22), "alerta", unreviewed), "Ya no se ve desde las 22:00 (duró 2 min)")
  same(line(local(24, 21, 58, 4)), "Ya no se ve desde las 21:58 (duró menos de 1 min)")
  same(["aviso", "info"].map { line(local(24, 23, 58, 4), $0) },
    Array(repeating: "Ya no está desde las 23:58 (duró 2 h)", count: 2))
  same(line(local(25, 9), "aviso"), "Ya no está desde hoy a las 09:00 (duró 11 h)", "otro día que el de la fila")
  same(line(local(28, 9), "aviso"), "Ya no está desde el 28 dic a las 09:00 (duró 3 días)")
  // Con unas horas que nadie pudo escribir en ese orden, no inventa cuánto duró.
  let wrong = rows(said("a", local(24, 21)), gone("b", local(24, 20), "Ya no está: ", ["until": iso(local(24, 22))]))[0]
  same(secondLine(wrong, now: noon), "Ya no se ve desde las 20:00")
  for level in ["alerta", "aviso"] {
    same(line(local(25, 9), level, accepted), "Ya no se avisa: lo aceptaste", "sigue ahí")
  }
  same(secondLine(rows(said("a", noon))[0], now: noon), nil)
  same(secondLine(rows(said("a", noon), note("b", noon))[0], now: noon), nil)

  // Dura desde que apareció, aunque después cambie lo que dice. El día es el que muestra la fila.
  let changed = rows(said("a", local(23, 9)), said("b", local(24, 9), ["detail": "otro"]), gone("c", local(24, 10)))[0]
  same(secondLine(changed, now: noon), "Ya no se ve desde las 10:00 (duró 1 día)")
}

/// Lo que la persona ve de una fila sin elegirla, lo que busca y lo que copia.
func testWholeStory() {
  let warning = ["level": "aviso"]
  let found = rows(
    said("a", local(24, 9), ["detail": "puerto 9222", "action": "Mira el Ñandú"]), note("b", local(24, 10)),
    said("c", local(24, 11), ["title": "Otra cosa", "detail": "puerto 9333"]),
    gone("d", local(24, 12), "Ya no está: ", ["detail": "puerto 9333"]),
    said("e", local(24, 13), warning.merging(["key": "e"]) { $1 }), gone("f", local(24, 14), accepted, ["key": "e"]))
  func search(_ query: String) -> [String] { filterRows(found, .all, openList(), query: query).map(\.id) }
  same(["9222", "9333", "nandu", "titulo a", "otra cosa"].map(search), Array(repeating: ["a"], count: 5),
    "todo lo que ha dicho")
  same(["lo marcaste", "ya no se ve", "cambió lo que"].map(search), Array(repeating: ["a"], count: 3), "y la historia")
  same([search("lo aceptaste"), search("apareció"), search("información")], [["e"], ["e", "a"], []])
  let counts = [LogFilter.alerts, .warnings, .info].map { filterRows(found, $0, openList(), query: "").count }
  same(counts, [1, 1, 0], "cuentan filas")

  // Al copiar, con la fecha completa.
  let day = when(local(24, 9), now: .distantFuture)
  same(day, "24 dic 2026 09:00:00")
  let copied = copyText(found[1], openList())
  inside(copied, "ALERTA · Procesos · 2026-12-24 11:00:00", "\nOtra cosa\n\npuerto 9333",
    "\n\n\(day) · Apareció\n24 dic 2026 10:00:00 · Lo marcaste como revisado\n24 dic 2026 11:00:00 · Cambió lo que dice\n")
  same(copied.hasSuffix("\n24 dic 2026 12:00:00 · Ya no se ve"), true, copied)
  same(copied.contains("Qué hacer"), false, "terminó, y no hay nada que hacer")
  // La acción de una alerta ya trae su título.
  same(actionParts("míralo") == ("Qué hacer:", "míralo"), true)
  same(actionParts("Haz esto ahora: desconecta la Mac.") == ("Haz esto ahora:", "desconecta la Mac."), true)
  let urgent = copyText(
    rows(said("a", local(24, 9), ["action": "Haz esto ahora: desconecta la Mac."]))[0], openList())
  same(urgent.hasSuffix("\n\nHaz esto ahora: desconecta la Mac."), true, urgent)
  let again = rows(said("a", local(24, 9)), gone("b", local(24, 10)), said("c", local(24, 11)))
  let last = copyText(again[0], openList())
  same(last.hasSuffix("Qué hacer: Acción c\n\n24 dic 2026 11:00:00 · Apareció\n"
    + "Antes · También salió el 24 dic 2026 a las 09:00, y duró 1 h"), true, last)
}

/// Con color fuerte está lo que falta revisar. Lo dice open.json, y no el registro.
func testWaitingRows() {
  let key = entry(1).0, change = ["level": "cambio", "state": "point"]
  func item(_ id: String, _ time: Date, _ changes: [String: Any] = [:]) -> OpenList {
    openList(entry(1, ["id": id, "ts": iso(time), "title": "Título"].merging(changes) { $1 }))
  }
  /// Cada fila del registro junto con la lista: su primer evento, y si falta revisarla.
  func look(_ open: OpenList, _ events: [String: Any]...) -> [String] {
    let logged = parseEvents(Data(events.flatMap { log($0.merging(["key": key]) { $1 }) }))
    return groupEvents(mergeEvents(logged, open)).map { "\($0.id) \(open.isWaiting($0) ? "falta" : "ya")" }
  }
  /// Lo que mandaría el botón de cada fila que lo tiene.
  func button(_ open: OpenList, _ events: [String: Any]...) -> [String] {
    let logged = parseEvents(Data(events.flatMap { log($0.merging(["key": key]) { $1 }) }))
    return groupEvents(mergeEvents(logged, open)).compactMap { open.entry(for: $0) }.filter { !$0.reviewed }.map(\.event.id)
  }
  let one = local(24, 1), two = local(24, 2), three = local(24, 3), four = local(24, 4), sure = openList()

  // Abierta, y revisada mientras sigue ahí: con la nota, o en un registro de antes de que hubiera notas.
  same(look(item("a", one), said("a", one)), ["a falta"])
  same(look(item("a", one, ["reviewed": true]), said("a", one), note("b", two)), ["a ya"])
  same(look(item("a", one, ["reviewed": true]), said("a", one)), ["a ya"])
  same(look(item("c", three), said("a", one), note("b", two), said("c", three)), ["a falta"], "cambió después de revisarla")

  // Terminó sin que nadie la revisara: sigue en rojo, y se puede marcar como revisada con lo que se ve.
  let detail = "detalle\n\nAntes: Otra\notro", ended = item("b", two, [
    "state": "resolved", "title": unreviewed + "Título", "detail": detail, "action": "míralo",
  ])
  same(look(ended, said("a", one), gone("b", two, unreviewed)), ["a falta"])
  let logged = parseEvents(log(said("a", one, ["key": key]), gone("b", two, unreviewed, ["key": key])))
  let red = groupEvents(mergeEvents(logged, ended))[0]
  same([red.event.title, red.event.detail, red.event.action], ["Título a", detail, "míralo"])
  let sent = ended.entry(for: red).map { [$0.key, $0.digest, $0.event.state.rawValue] }
  same(sent, [key, entry(1).1["digest"] as! String, "resolved"])
  same(secondLine(red, now: noon), "Ya no se ve desde las 02:00 (duró 1 h)")
  same(look(sure, said("a", one), gone("b", two, unreviewed), note("c", three)), ["a ya"], "ya la revisó")
  same(look(sure, said("a", one), gone("b", two, unreviewed)), ["a ya"], "y no había notas")
  same(look(sure, said("a", one), gone("b", two)), ["a ya"], "no hay nada que revisar")
  same(look(ended), ["b falta"], "con el registro borrado")

  // Si vuelve, lo pendiente es de la fila nueva.
  same(look(item("c", three), said("a", one), gone("b", two, unreviewed), said("c", three)), ["c falta", "a ya"])

  // La lista va atrás: se escribe después del registro, y puede no haberse podido. Lo nuevo no lo revisó nadie, y no hay
  // botón, porque marcaría lo de antes.
  let old = item("a", one), seen = item("a", one, ["reviewed": true])
  same(look(seen, said("a", one), note("b", two), said("c", three)), ["a falta"], "cambió después de revisarla")
  same(button(seen, said("a", one), note("b", two), said("c", three)), [])
  same(look(seen, said("a", one), said("c", two), note("d", three)), ["a falta"], "la nota es de lo de antes")
  same(look(old, said("a", one), said("c", two)), ["a falta"])
  same(button(old, said("a", one), said("c", two)), [], "se ve lo nuevo, y se marcaría lo de antes")
  same(look(old, said("a", one), gone("b", two, unreviewed)), ["a falta"])
  same(button(old, said("a", one), gone("b", two, unreviewed)), [])
  same(look(old, said("a", one), note("b", two)), ["a falta"], "manda la lista")
  same(button(old, said("a", one), note("b", two)), ["a"])
  same(look(seen, said("a", one), note("b", two), gone("c", three)), ["a ya"], "revisada, y terminó")
  same(look(old, said("a", one), gone("b", two, unreviewed), said("c", three), note("d", four)), ["c ya", "a falta"])

  // Un cambio ya pasó: revisado, sale de la lista.
  same(look(item("a", one, change), said("a", one, change)), ["a falta"])
  same(look(sure, said("a", one, change), note("b", two)), ["a ya"])
  same(look(sure, said("a", one, change)), ["a ya"])
  same(look(item("b", two, change), said("a", one, change), said("b", two, change)), ["b falta", "a ya"])

  // Si de la lista falta algo, no se da por revisado lo que nadie marcó.
  let lost = openList(entry(7, ["code": "pending_lost", "level": "aviso", "ts": iso(four)]))
  for open in [parseOpen(.unreadable), parseOpen(.missing), lost] {
    func unsure(_ events: [String: Any]...) -> [String] {
      let logged = parseEvents(Data(events.flatMap { log($0) }))
      return groupEvents(logged).map { "\($0.id) \(open.isWaiting($0) ? "falta" : "ya")" }
    }
    same(unsure(said("a", one), gone("b", two, unreviewed)), ["a falta"])
    same(unsure(said("a", one, change)), ["a falta"])
    same(unsure(said("a", one, change), note("b", two)), ["a ya"])
    same(unsure(said("a", one), gone("b", two, unreviewed), said("c", three)), ["c falta", "a ya"])
    same(unsure(said("a", one), gone("b", two)), ["a ya"])
    same(unsure(said("a", one, ["level": "limpio", "state": "point"])), ["a ya"])
  }
  same(look(sure, said("a", one)), ["a falta"], "alguien la quitó de la lista")
}

/// Lo que se ve de una fila: qué hacer mientras falte revisarla, aunque se haya perdido la lista. Después, ni eso ni que
/// «nadie la revisó».
func testVisibleRows() {
  let key = ["key": entry(1).0], one = local(24, 1), two = local(24, 2), three = local(24, 3)
  func look(_ open: OpenList, _ events: [String: Any]...) -> [String?] {
    let row = groupEvents(mergeEvents(parseEvents(Data(events.flatMap { log($0.merging(key) { $1 }) })), open))[0]
    let event = open.visible(row), copied = copyText(row, open)
    same(copied.contains(event.heading), true, copied)
    same(copied.contains("Qué hacer: "), event.action != nil, copied)
    return [event.title, event.action]
  }
  let start = said("a", one), end = gone("b", two, unreviewed), reviewed = note("c", three)
  let lost = openList(entry(7, ["code": "pending_lost", "level": "aviso"]))
  for open in [parseOpen(.unreadable), parseOpen(.missing), lost] {
    let row = groupEvents(parseEvents(log(start, said("c", one.addingTimeInterval(60), ["action": "Lo último"]), end)))[0]
    same(open.visible(row).action, "Lo último", "falta revisarla")
    inside(copyText(row, open), "\n\nQué hacer: Lo último\n\n")
    same(open.visible(groupEvents(parseEvents(log(start, end, reviewed)))[0]).action, nil, "ya la revisó")
  }
  same(look(openList(), start, end), ["Título a", nil], "terminó, y no falta nada")
  same(look(openList(), start, end, reviewed), ["Título a", nil])
  same(look(openList(), start, gone("b", two)), ["Título a", nil])
  same(look(openList(), start), ["Título a", "Acción a"])
  let seen = openList(entry(1, ["id": "a", "ts": iso(one), "title": "Título a", "action": "Acción a", "reviewed": true]))
  same(look(seen, start, reviewed), ["Título a", "Acción a"], "revisada, y sigue ahí")

  // Con el registro borrado, la fila empieza por su final.
  let waiting = openList(entry(1, [
    "id": "b", "ts": iso(two), "state": "resolved", "title": unreviewed + "Título", "action": "míralo",
  ]))
  same(look(waiting, end), [unreviewed + "Título", "míralo"])
  same(look(openList(), end, reviewed), ["Ya no se ve: Título", nil])
  same(look(openList(), gone("b", two)), ["Ya no está: Título", nil])

  // Se encuentra buscando «nadie la revisó» solo mientras sea verdad.
  func finds(_ open: OpenList, _ events: [String: Any]...) -> [Bool] {
    let found = groupEvents(mergeEvents(parseEvents(Data(events.flatMap { log($0.merging(key) { $1 }) })), open))
    return ["nadie la revisó", "ya no se ve", "título"].map { !filterRows(found, .all, open, query: $0).isEmpty }
  }
  for found in [finds(waiting, start, end), finds(waiting, end), finds(lost, start, end)] { same(found, [true, true, true]) }
  for events in [[start, end], [end], [start, end, reviewed], [end, reviewed]] {
    let found = groupEvents(parseEvents(Data(events.flatMap { log($0.merging(key) { $1 }) })))
    same(filterRows(found, .all, openList(), query: "nadie la revisó").count, 0, "\(events.count)")
    same(filterRows(found, .all, openList(), query: "ya no se ve").count, 1, "\(events.count)")
  }
}

/// La espera como la vio la app, con lo que se lee del archivo cada pocos segundos.
func testSeenWait() {
  let old = now.addingTimeInterval(-9000), future = now.addingTimeInterval(9000)
  func after(_ seconds: Double) -> Date { now.addingTimeInterval(seconds) }
  func look(_ reads: (days: Int?, changed: Date?)...) -> [Wait] {
    var seen = SeenWait()
    return reads.enumerated().map { seen.update(Wait(days: $1.days, changed: $1.changed), now: after(Double($0))) }
  }
  same(look((7, nil), (7, nil)), [Wait(), Wait()], "nunca eligió")
  same(look((3, old), (3, old)), [Wait(days: 3, changed: old), Wait(days: 3, changed: old)])
  same(look((7, nil), (3, after(1)))[1], Wait(days: 3, changed: after(1)))
  same(look((3, old), (nil, after(1)))[1], Wait(days: nil, changed: after(1)))

  // Con una hora del futuro vale cuándo la vio, también cuando esa hora llega.
  same(look((3, future), (3, future), (3, future)), Array(repeating: Wait(days: 3, changed: now), count: 3))
  same(look((3, future), (1, future), (1, future)).last, Wait(days: 1, changed: after(1)))

  // El reloj se puede corregir con la app abierta, sin que el archivo cambie: vale cuándo la vio con la hora nueva.
  var seen = SeenWait()
  let shown = [9001.0, 0, 1, 9002].map { seen.update(Wait(days: 3, changed: future), now: after($0)).changed }
  same(shown, [future, now, now, now])

  // Sin el archivo son 7: si antes eran otros, el número cambió, y no se sabe a qué hora.
  same(look((3, old), (7, nil), (7, nil)).suffix(2), [Wait(days: 7, changed: after(1)), Wait(days: 7, changed: after(1))])
  same(look((nil, old), (7, nil)).last, Wait(days: 7, changed: after(1)), "lo dañado podía ser cualquiera")
  same(look((7, old), (7, nil), (7, nil)).last, Wait(days: 7, changed: old), "es el mismo número")
}

/// La historia, con la hora de cada cosa.
func testStory() {
  func story(_ row: LogRow, _ now: Date = noon) -> [String] { storyLines(row, now: now).map { "\($0.when) | \($0.what)" } }
  let test = ["section": 0, "title": "Esta es una alerta de prueba"] as [String: Any]
  let tests = rows(
    said("a", local(24, 21, 45, 1), test), gone("b", local(24, 21, 47, 56)), said("c", local(24, 21, 58, 4), test),
    gone("d", local(24, 22, 0, 22)))
  same(tests.map { story($0) }, [
    ["Ayer 21:58:04 | Apareció", "Ayer 22:00:22 | Ya no se ve", "Antes | También salió ayer a las 21:45, y duró 2 min"],
    ["Ayer 21:45:01 | Apareció", "Ayer 21:47:56 | Ya no se ve", "Después | Volvió a salir ayer a las 21:58"],
  ])
  let warning = ["level": "aviso"]
  let reviewed = rows(
    said("a", local(24, 10, 56, 54), warning), note("b", local(24, 11, 4, 10)),
    gone("c", local(24, 19, 2, 31), "Ya no está: ", warning))[0]
  same(story(reviewed),
    ["Ayer 10:56:54 | Apareció", "Ayer 11:04:10 | Lo marcaste como revisado", "Ayer 19:02:31 | Ya no está"])
  same(story(reviewed, local(30, 12)).first, "24 dic 10:56:54 | Apareció")

  let known = rows(
    said("a", local(24, 9), warning), note("b", local(24, 10), "Aceptado al instalar"),
    gone("c", local(24, 11), accepted, warning), note("d", local(24, 12), "Otra nota"))[0]
  same(row(known), ["Apareció", "Lo aceptaste al instalar", "Ya no se avisa: lo aceptaste", "Otra nota"], "sigue ahí")

  // Cambia lo que dice, o avisa otra vez lo mismo: la alerta de prueba se puede pedir dos veces seguidas.
  let changed = rows(
    said("a", local(24, 9)), said("b", local(24, 10), ["title": "Título a", "detail": "otro"]), note("c", local(24, 11)),
    said("d", local(24, 12), ["title": "Título a", "detail": "otro"]), said("e", local(24, 13), ["level": "aviso"]))[0]
  same(row(changed),
    ["Apareció", "Cambió lo que dice", "Lo marcaste como revisado", "Volvió a salir", "Cambió lo que dice"])

  // Si solo apareció, la fila ya dice cuándo.
  same(story(rows(said("a", noon))[0]), [])
  same(story(rows(gone("a", noon))[0]), [])
  same(story(rows(note("a", noon))[0]), [])
  same(row(rows(gone("a", local(24, 10)), note("b", local(24, 11)))[0]), ["Ya no se ve", "Lo marcaste como revisado"])

  // Una que cambia a cada rato no llena la ventana.
  func long(_ count: Int) -> [(when: String, what: String)] {
    let events = (0..<count).map { log(said("e\($0)", local(24, 0, 0, $0), ["detail": "\($0)"])) }
    return storyLines(groupEvents(parseEvents(Data(events.joined())))[0], now: noon)
  }
  same([long(30).count, long(100).count, long(101).count, long(5000).count], [30, 100, 101, 101])
  same(long(5000).prefix(2).map(\.what), ["Apareció", "Hay 4900 eventos más en medio. «Exportar…» los guarda todos."])
  same(long(101)[1].what, "Hay 1 evento más en medio. «Exportar…» los guarda todos.")
  same([long(5000)[2].when, long(5000)[100].when], ["Ayer 01:21:41", "Ayer 01:23:19"], "quedan los más nuevos")

  func row(_ row: LogRow) -> [String] { storyLines(row, now: noon).map(\.what) }
}

// --- El estado ---

func testIconState() {
  same(iconState(status(), now: now), .ok)
  same(iconState(status(ago: 660), now: now), .ok)
  same(iconState(status(ago: 661), now: now), .stale, "la vigilancia se detuvo")
  same(iconState(status(ago: -1), now: now), .stale, "una hora futura no demuestra nada")
  same(iconState(status(ago: 0, ["ts": NSNull()]), now: now), .stale)
  same(iconState(nil, now: now), .stale)
  same(iconState(status("change"), now: now), .change)
  same(iconState(status("setup"), now: now), .setup)
  same(iconState(status("alert"), now: now), .alert)
  same(iconState(status("change", ago: 661), now: now), .stale)
  same(iconState(status("setup", ago: 661), now: now), .stale)
  same(iconState(status("alert", ago: 661), now: now), .alert, "que se detenga no apaga una alerta")

  // Nunca «Todo limpio» con algo sin mirar o sin revisar, diga lo que diga el estado.
  same(iconState(status("ok", ["incomplete": true]), now: now), .change)
  same(iconState(status("ok", ["incomplete": NSNull()]), now: now), .change)
  same(iconState(status(), open: openList(entry(1)), now: now), .alert)
  same(iconState(status("setup"), open: openList(entry(1)), now: now), .alert)
  same(iconState(nil, open: openList(entry(1)), now: now), .alert)
  same(iconState(status(), open: openList(entry(1, ["level": "aviso"])), now: now), .change)
  same(iconState(status(), open: openList(entry(1, ["level": "cambio", "state": "point"])), now: now), .change)
  same(iconState(status(), open: parseOpen(.unreadable), now: now), .change)
  same(iconState(status(), open: openList(entry(1, ["level": "info", "reviewed": false])), now: now), .ok)
  let reviewed = openList(entry(1, ["reviewed": true]))
  same(iconState(status(), open: reviewed, now: now), .ok, "una alerta revisada no es roja")

  for bad in ["{", "[]", "{}", "{\"state\": \"stale\"}", "{\"state\": \"bien\"}", "null", ""] {
    same(parseStatus(.data(Data(bad.utf8))), nil, bad)
  }
  same(parseStatus(.missing), nil)
  same(parseStatus(.unreadable), nil)
  same(status("ok", ["fda": NSNull()])?.fda, nil)
  same(status("ok", ["fda": false])?.fda, false)
  same(status("ok", ["ts": 5, "full_ts": "x", "fda": "sí"]).map { [$0.ts, $0.fullTs] }, [nil, nil])
}

/// Las secciones que no se pudieron mirar, como las entiende events.py. Con cualquier duda, todas.
func testUnchecked() {
  let values: [Any] = [
    [Int](), [9], [9, 10], [10, 9, 9], Array(1...13), [0], [14], [-1], [9, 14], [true], [false], ["9"], [[9]],
    [NSNull()], [9.5], [1e30], 9, "9", true, NSNull(), ["9": 9],
  ]
  var texts = values.map { String(decoding: json(["state": "ok", "unchecked": $0]), as: UTF8.self) }
  texts += [#"{"state": "ok"}"#, #"{"state": "ok", "unchecked": [99999999999999999999999]}"#]
  let place = Place(testRoot: folder)
  let program = """
    import sys
    sys.path.insert(0, sys.argv[1])
    import events
    folder = events.Folder(sys.argv[2])
    for text in sys.argv[3:]:
        print(*sorted(events.unchecked_sections(folder, events.parse_object(text))))
    """
  let words = [place.python, "-I", "-B", "-c", program, place.code + "/lib", place.data] + texts
  let answer = run(words, environment: place.environment)
  let expected = answer.output.components(separatedBy: "\n").dropLast()
  same(expected.count, texts.count, answer.error)
  same([expected.first, expected.last], ["", "1 2 3 4 5 6 7 8 9 10 11 12 13"])
  for (text, sections) in zip(texts, expected) {
    let found = parseStatus(.data(Data(text.utf8)))!.unchecked.sorted()
    same(found.map(String.init).joined(separator: " "), sections, text)
  }
}

func testHiddenIcon() {
  let all: [IconState] = [.ok, .change, .alert, .setup, .stale]
  same(all.filter { showsIcon(hidden: true, $0) }, [.alert, .stale], "vuelve si hay algo que mirar")
  same(all.filter { showsIcon(hidden: false, $0) }, all)
}

func testClearedLogKeepsAlert() {
  let open = openList(entry(1), entry(2, ago: 5, ["reviewed": true]), entry(3, ago: 7, ["level": "aviso"]))
  same(iconState(status("alert"), open: open, now: now), .alert)
  let shown = mergeEvents(parseEvents(Data()), open)
  same(ids(shown), ["e1", "e2", "e3"], "lo abierto se ve aunque el registro se borre")

  // Con el registro entero no salen dos veces, y lo que se ve es lo que se marca como revisado.
  let events = parseEvents(log(event("e3", ago: 7, ["title": "viejo"]), event("otro", ago: 6), event("e1")))
  let merged = mergeEvents(events, open)
  same(ids(merged), ["e1", "e2", "otro", "e3"])
  same(merged[3].title, "Título e3")
  same(open.entry(for: merged[0])?.digest, String(format: "%016x", 1001))
  same(open.entry(for: merged[2]), nil)

  let many = (0..<5000).map { index in parseEvents(log(event("m\(index)")))[0] }
  let full = mergeEvents(many, openList(entry(1, ago: 9000)))
  same([full.count, full.filter { $0.id == "e1" }.count], [5000, 1], "lo abierto nunca queda fuera")
}

func testOpenList() {
  let good = entry(1)
  same(openList(good), openList(good))
  same([openList(good).damaged, openList().damaged, parseOpen(.missing).damaged], [false, false, false])
  same([parseOpen(.unreadable).damaged, parseOpen(.data(Data("{".utf8))).damaged], [true, true])
  let bad: [(String, [String: Any])] = [
    entry(2, ["digest": "corto"]), entry(3, ["reviewed": "no"]), entry(4, ["key": "0000000000000001"]),
    entry(5, ["level": "limpio"]), entry(6, ["state": "resolved", "reviewed": true]), entry(7, ["ts": "x"]), entry(8, ["code": NSNull()]),
    ("--help", entry(9, ["key": "--help"]).1), entry(10, ["title": String(repeating: "x", count: 4001)]),
  ]
  for item in bad {
    let list = openList(good, item)
    same(Array(list.entries.keys), [good.0], "\(item)")
    same(list.damaged, true, "\(item)")
  }
  checkSameEntriesAsPython()

  // events.py acepta cualquier signo entre la fecha y la hora.
  let spaced = openList(entry(1, ["ts": iso(5).replacingOccurrences(of: "T", with: " ")]))
  same([spaced.waiting.count, spaced.damaged ? 1 : 0], [1, 0])

  // Dos con el mismo identificador son dos filas, y se marca como revisada la que se ve.
  let twins = openList(entry(1, ["id": "a", "title": "uno"]), entry(2, ago: 5, ["id": "a", "title": "dos"]))
  let rows = mergeEvents(parseEvents(log(event("a", ago: 9, ["title": "viejo"]), event("b", ago: 9))), twins)
  same(rows.map(\.title), ["uno", "dos", "Título b"])
  same(Set(ids(rows)).count, 3)
  same(rows.map { twins.entry(for: $0)?.key }, ["0000000000000001", "0000000000000002", nil])
  same(twins.waiting.map { row in rows.contains { $0.id == row.event.id } }, [true, true])
  // La tabla puede seguir con lo que leyó antes de que cambiara la lista.
  same(openList(entry(1, ["id": "a", "title": "otro"])).entry(for: rows[0]), nil)

  // Lo más grave primero y, si es igual, lo más nuevo.
  let list = openList(
    entry(1, ago: 9, ["level": "cambio"]), entry(2, ago: 8, ["level": "aviso"]), entry(3, ago: 7), entry(4, ago: 6),
    entry(5, ["reviewed": true]), entry(6, ["level": "info"]))
  same(list.waiting.map(\.event.id), ["e4", "e3", "e2", "e1"])
}

/// Una entrada vale para la app si vale para events.py: si no, uno diría «dañada» y el otro no la mostraría.
func checkSameEntriesAsPython() {
  let nothing = NSNull(), long = String(repeating: "x", count: 65)
  let changes: [[String: Any]] = [
    [:], ["state": "point"], ["state": "resolved"], ["state": "resolved", "reviewed": true], ["state": "ended"],
    ["state": "resolved", "level": "aviso"], ["state": "resolved", "level": "cambio"], ["level": "actualizacion"],
    ["level": "info"], ["id": ""], ["id": long], ["id": String(long.dropLast())], ["id": nothing], ["title": ""],
    ["title": nothing], ["detail": ""], ["detail": nothing], ["action": ""], ["action": nothing], ["code": ""],
    ["code": nothing], ["section": nothing], ["section": "2"], ["section": true], ["section": -1], ["ts": nothing],
    ["digest": "00000000000003E9"], ["digest": "00000000000003e9\n"], ["digest": "3e9"], ["reviewed": nothing],
    ["action": String(repeating: "á", count: 4000)], ["action": String(repeating: "á", count: 4001)],
  ]
  let place = Place(testRoot: folder)
  let program = """
    import json, sys
    sys.path.insert(0, sys.argv[1])
    import events
    for text in sys.argv[2:]:
        (key, raw), = json.loads(text).items()
        print(events.parse_entry(key, raw) is not None)
    """
  let texts = changes.map { changes in
    let item = entry(1, changes)
    return String(decoding: json([item.0: item.1]), as: UTF8.self)
  }
  let words = [place.python, "-I", "-B", "-c", program, place.code + "/lib"] + texts
  let answer = run(words, environment: place.environment)
  let expected = answer.output.split(separator: "\n").map { $0 == "True" }
  same(expected.count, texts.count, answer.error)
  same(expected.contains(true) && expected.contains(false), true)
  for (index, isGood) in expected.enumerated() {
    same(parseOpen(.data(Data(texts[index].utf8))).entries.count == 1, isGood, "\(changes[index])")
  }
}

/// Una alerta que ya no se ve y que nadie revisó sigue en rojo, y el registro lo dice.
func testEndedAlert() {
  let title = "Ya no se ve, y nadie la revisó: Conexión"
  let list = openList(entry(1, ["state": "resolved", "title": title]))
  let key = ["key": entry(1).0]
  let logged = parseEvents(log(
    event("e0", ago: 60, key), event("e1", key.merging(["state": "resolved", "title": title]) { $1 })))
  same([list.damaged, list.waiting.isEmpty], [false, false])
  same(iconState(status(), open: list, now: now), .alert)
  same(summarize(status("alert"), open: list, version: nil, wait: Wait(), now: now).message, "1 alerta sin revisar")
  same(findHiddenAlert(status("alert"), list, log: logged), nil)

  let events = mergeEvents(logged, list), rows = groupEvents(events)
  same(stories(rows), [["e0", "e1"]])
  same(list.entry(for: rows[0])?.reviewed, false, "se puede marcar como revisada")
  same(list.entry(for: rows[0])?.event.state, .resolved, "y lo que se marca es que terminó")
  same(pickEvent(nil, in: events, rows: rows, open: list, hidden: nil, state: .alert, justStopped: false), "e1")

  // Se avisa si la app no estaba abierta. Si ya avisó, que deje de verse no es otra alerta.
  let news = Announcer.fresh(list)
  same([news.notices.map(\.body), news.alerts.map(\.title)], [[title], [title]])
  var announcer = Announcer(saved: [])
  _ = announcer.news(openList(entry(1)), state: .alert, newVersion: nil)
  same(announcer.news(list, state: .alert, newVersion: nil).hasAlert, false)

}

extension Announcer {
  static func fresh(_ open: OpenList) -> News {
    var announcer = Announcer(saved: [])
    return announcer.news(open, state: .alert, newVersion: nil)
  }
}

/// Debajo de la tabla, cuando no se ve todo.
func testTableNote() {
  same(tableNote(count: 0, logIsDamaged: false), nil)
  same(tableNote(count: 0, logIsDamaged: true), nil, "sin filas, lo dice en el centro")
  same(tableNote(count: 2, logIsDamaged: true), "El registro no se puede leer: solo se ve lo que sigue abierto.")
  same(tableNote(count: maxEvents - 1, logIsDamaged: false), nil)
  same(tableNote(count: maxEvents, logIsDamaged: false),
    "Se ven los 5000 eventos más recientes. «Exportar…» los guarda todos.")
}

func testSummary() {
  func text(_ status: GuardStatus?, _ open: OpenList = OpenList(), browserWatch: Bool = false) -> String {
    summarize(status, open: open, version: "1.2.0", wait: Wait(), now: now, browserWatch: browserWatch).message
  }
  same(text(status()), "Todo limpio")
  // Con una alerta revisada que sigue ahí no está limpio. Dice lo mismo que events.py.
  let reviewed = [entry(1, ["reviewed": true]), entry(2, ["reviewed": true]), entry(3, ["reviewed": true, "level": "aviso"])]
  same(text(status(), openList(reviewed[0], reviewed[2])), "Nada nuevo: sigue abierta 1 alerta que ya revisaste")
  same(text(status(), openList(reviewed[0], reviewed[1])), "Nada nuevo: siguen abiertas 2 alertas que ya revisaste")
  same(text(status(), openList(reviewed[2])), "Todo limpio")
  // Con una parte sin mirar, tampoco. Si además hay alertas revisadas, eso va antes.
  for sections in [[1], [7], [9], [6, 7, 12], Array(1...13)] {
    same(text(status("ok", ["unchecked": sections])), unseen, "\(sections)")
  }
  same(text(before110), unseen, "la versión 1.0.0 no decía qué no pudo mirar")
  same(text(status(), parseOpen(.missing)), unseen, "se perdió lo que habían encontrado")
  same(text(status("ok", ["unchecked": [7]]), openList(reviewed[0])), "Nada nuevo: sigue abierta 1 alerta que ya revisaste")
  same(text(status("change", ["unchecked": [7]]), openList(entry(1, ["level": "aviso"]))), "1 aviso sin revisar")
  same(text(status("ok", ago: 700, ["unchecked": [7]])), "La vigilancia parece detenida")
  same(iconState(status("ok", ["unchecked": [7]]), now: now), .ok, "el color no cambia: la persona ya marcó el aviso")
  // Sin una revisión completa reciente, tampoco, y lo que le faltó a la de antes ya no dice nada.
  same(text(status("ok", ["full_ts": iso(660)])), "Todo limpio")
  for time in [NSNull(), iso(661), iso(8 * 3600), iso(-1)] as [Any] {
    let late = status("ok", ["full_ts": time])
    same(text(late), notRecent, "\(time)")
    same(text(status("ok", ["full_ts": time, "unchecked": [7]])), notRecent, "\(time)")
    same(text(late, openList(reviewed[0])), "Nada nuevo: sigue abierta 1 alerta que ya revisaste", "\(time)")
    same(text(late, openList(entry(1, ["level": "aviso"]))), "1 aviso sin revisar", "\(time)")
    same(iconState(late, now: now), .ok, "\(time)")
  }
  // Lo que se abrió y no se entendió sigue en duda aunque alguien marque el aviso.
  for code in ["npm_settings_not_understood", "yarn_settings_not_understood", "settings_not_understood"] {
    same(text(status(), openList(warning(1, code, section: 10, ["reviewed": true]))), unseen, code)
  }
  same(text(nil), "Sin datos: la vigilancia no está corriendo")
  same(text(status(ago: 700)), "La vigilancia parece detenida")
  same(text(status("setup")), "Falta terminar la instalación")
  same(text(status("change", ["incomplete": true])), "Una revisión quedó incompleta")
  same(text(status("alert")), "Falta confirmar si una alerta sigue abierta")
  same(text(status("alert"), openList(entry(1))), "1 alerta sin revisar")
  same(text(status("alert", ago: 700), openList(entry(1))), "1 alerta sin revisar. La vigilancia parece detenida")
  // Lo que no se entiende de open.json no desaparece sin decirlo.
  let part = openList(entry(1, ["level": "aviso"]), entry(2, ["digest": "x"]))
  for list in [parseOpen(.unreadable), part] {
    same(text(status("alert"), list), "Hay una alerta, pero la lista de lo que falta revisar está dañada")
  }
  same(text(status("change"), part), "1 aviso sin revisar, y hay algo más que no se puede leer")
  same(text(status(), parseOpen(.unreadable)), "La lista de lo que falta revisar está dañada")
  same(text(nil, openList(entry(1))), "1 alerta sin revisar. Sin datos: la vigilancia no está corriendo")
  same(text(status("change"), openList(
    entry(1, ["level": "cambio"]), entry(2, ["level": "aviso"]), entry(3, ["level": "aviso"]))),
    "2 avisos y 1 cambio sin revisar")
  same(text(status("alert"), openList(entry(1, ["level": "cambio"]), entry(2, ["level": "aviso"]), entry(3), entry(4))),
    "2 alertas, 1 aviso y 1 cambio sin revisar")
  // El permiso que falta solo se nombra si la persona encendió «Vigilar tu navegador»: apagada no hace falta para nada,
  // y la revisión puede quedar incompleta por otra cosa.
  same(text(status("change", ["incomplete": true, "fda": false])), "Una revisión quedó incompleta",
    "apagada, no se reclama el permiso")
  for fda in [NSNull(), "sí"] as [Any] {
    let incomplete = status("change", ["incomplete": true, "fda": fda])
    same(text(incomplete), "Una revisión quedó incompleta", "apagada, \(fda)")
    same(text(incomplete, browserWatch: true), "Una revisión quedó incompleta", "sin saber si está, \(fda)")
  }
  same(text(status("change", ["incomplete": true, "fda": false]), browserWatch: true),
    "Una revisión quedó incompleta: falta el permiso de Acceso total al disco")

  let summary = summarize(status(ago: 150), open: OpenList(), version: "1.2.0", wait: Wait(), now: now)
  same([summary.lastCheck, summary.version], ["hace 2 min", "1.2.0"])
  same(summarize(nil, open: OpenList(), version: nil, wait: Wait(), now: now).lastCheck, "sin datos")
  same([5, 59, 60, 3599, 3600, 86399, 86400, 200_000].map { ago(now.addingTimeInterval(-$0), now: now) },
    [
      "hace un momento", "hace un momento", "hace 1 min", "hace 59 min", "hace 1 h", "hace 23 h", "hace 1 día",
      "hace 2 días",
    ])
  same(ago(now.addingTimeInterval(5), now: now), "sin datos")
}

func testCheckNow() {
  let asked = CheckState.asked(now)
  func next(_ state: CheckState, _ lastCheck: Double?, _ seconds: Double) -> CheckState {
    state.next(lastCheck: lastCheck.map { now.addingTimeInterval($0) }, now: now.addingTimeInterval(seconds))
  }
  same(next(asked, -1, 5), asked, "la revisión anterior no cuenta")
  same(next(asked, nil, 60), asked)
  same(next(asked, 7, 8), .idle)
  same(next(asked, -1, 61), .unanswered(now))
  same(next(.unanswered(now), -1, 300), .unanswered(now))
  same(next(.unanswered(now), 200, 300), .idle, "respondió tarde")
  same(next(.idle, 5, 5), .idle)
  // Si el reloj vuelve atrás, un pedido del futuro no demuestra nada: ni esperar ni «No se sabe» hasta que llegue su hora.
  for state in [asked, .unanswered(now), .asked(now, first: now), .unanswered(now, first: now)] {
    same(next(state, -9000, -3600), .idle)
    same(next(state, nil, -1), .idle)
  }
  // status.json no guarda fracciones de segundo.
  same(next(.asked(now.addingTimeInterval(0.7)), 0, 1), .idle)

  // Al pulsar otra vez: si no hubo ninguna señal desde un pedido, se recuerda el primero.
  func at(_ seconds: Double) -> Date { now.addingTimeInterval(seconds) }
  func again(_ state: CheckState, sign: Double?) -> CheckState {
    state.askAgain(sign.flatMap { status(ago: -$0) }, now: at(500))
  }
  same(again(.idle, sign: -9), .asked(at(500)))
  same(again(.unanswered(now), sign: -9), .asked(at(500), first: now))
  same(again(.unanswered(now), sign: 9), .asked(at(500)), "dio una señal: es un primer pedido")
  same(again(.unanswered(now), sign: nil), .asked(at(500), first: now), "sin datos no se sabe si la dio")
  same(again(.unanswered(at(100), first: now), sign: -9), .asked(at(500), first: now))
  same(again(.unanswered(at(100), first: now), sign: 9), .asked(at(500), first: at(100)), "contestó solo al primero")
  same(again(.unanswered(at(100), first: now), sign: 109), .asked(at(500)))
  same(again(.asked(at(100), first: now), sign: -9), .asked(at(500), first: now))
  same(again(.asked(at(100), first: now), sign: 9), .asked(at(500)))
  // Con eso siguen los 60 segundos, desde el último.
  same(next(.asked(at(100), first: now), -1, 160), .asked(at(100), first: now))
  same(next(.asked(at(100), first: now), -1, 161), .unanswered(at(100), first: now))
  same(next(.asked(at(100), first: now), 107, 108), .idle)
}

/// Lo que otro programa le pide a la app con un archivo: mostrar el ícono, o abrir la ventana al terminar de instalar.
func testRequests() {
  let place = Place(testRoot: folder)
  var found: [Requests] = []
  mkdir(place.data, 0o700)
  let monitor = Monitor(place: place)
  monitor.onRead = { found.append($0) }
  monitor.start()
  func reads(_ expected: Requests, line: UInt = #line) {
    let before = found.count
    for _ in 1...2 { monitor.refresh() }  // la primera lectura pudo empezar antes de escribir el archivo
    wait { found.count > before + 1 }
    same(found.last, expected, line: line)
  }
  func file(_ name: String) -> URL { URL(fileURLWithPath: place.data + "/request-show-" + name) }
  reads(Requests())
  try! Data().write(to: file("window"))
  reads(Requests(icon: false, window: true))
  try! Data().write(to: file("icon"))
  reads(Requests(icon: true, window: true))
  for name in ["window", "icon"] { try! FileManager.default.removeItem(at: file(name)) }
  reads(Requests())

  // Si el pedido no se puede borrar, se atiende una sola vez: si no, la ventana se abriría cada pocos segundos.
  var asked = Asked()
  same([true, true, false, true].map { asked.isNew($0) }, [true, false, false, true])
}

/// Lo mismo con el Monitor y la orden de verdad: pulsar otra vez, como dice el consejo, no demuestra que la vigilancia
/// funcione.
func testCheckAgain() {
  let place = Place(testRoot: folder), start = Date()
  var time = start, reads = 0
  func at(_ seconds: Double) -> Date { start.addingTimeInterval(seconds) }
  func write(sign: Double, full: Double) {
    let fields: [String: Any] = [
      "state": "ok", "ts": iso(at(sign)), "full_ts": iso(at(full)), "fda": true, "incomplete": false,
      "unchecked": [Int](),
    ]
    try! json(fields).write(to: URL(fileURLWithPath: place.data + "/status.json"), options: .atomic)
  }
  mkdir(place.data, 0o700)
  write(sign: -300, full: -300)
  let monitor = Monitor(place: place, clock: { time })
  monitor.onRead = { _ in reads += 1 }
  monitor.start()
  func pass(to seconds: Double) {
    time = at(seconds)
    let before = reads
    for _ in 1...2 { monitor.refresh() }  // la primera lectura pudo empezar antes de escribir el archivo
    wait { reads > before + 1 }
  }
  func press(_ seconds: Double) -> String? {
    time = at(seconds)
    var answers: [String?] = []
    monitor.checkNow { answers.append($0) }
    wait { !answers.isEmpty }
    same(answers.count, 1)
    return answers[0]
  }
  /// Cuántas de las filas dicen ✓ por lo que hizo la vigilancia. «Vigilar tu navegador» no depende de ella: se mira aparte.
  func goods() -> Int {
    let found = parseStatus(readContents(place.data + "/status.json", limit: maxSmall))
    let rows = protections(found, open: OpenList(), check: monitor.check, list: nil, wait: Wait(), now: time)
    return rows.filter { $0.kind != .browserWatch && $0.state == .good }.count
  }
  func checkLine() -> MenuLine {
    let lines = menuLines(monitor.summary, open: monitor.open, update: Update(), check: monitor.check)
    return lines[lines.firstIndex(of: .item("Abrir mac-code-guard…", .open(.overview)))! + 1]
  }
  pass(to: 0)
  same(goods(), 5)

  // Uno que no se pudo hacer no dice nada de la vigilancia.
  mkdir(place.data + "/request-check", 0o700)
  same(press(0) == nil, false)
  same([monitor.check], [.idle])
  same(goods(), 5)
  rmdir(place.data + "/request-check")

  // El primer pedido no cambia nada hasta que pasan 60 segundos sin respuesta.
  same(press(0), nil)
  same(FileManager.default.fileExists(atPath: place.data + "/request-check"), true, "se pidió de verdad")
  same([monitor.check], [.asked(start)])
  same(goods(), 5)
  pass(to: 61)
  same([monitor.check], [.unanswered(start)])
  same(monitor.advice?.title, "La vigilancia no respondió")
  same(goods(), 0)

  // Otra vez, y otra, y otra.
  for (pressed, late) in [(70.0, 131.0), (140, 201), (210, 271)] {
    same(press(pressed), nil)
    same([monitor.check], [.asked(at(pressed), first: start)])
    same(checkLine(), .text("Revisando…"))
    same(goods(), 0, "todavía no dio ninguna señal")
    pass(to: late)
    same([monitor.check], [.unanswered(at(pressed), first: start)])
    same(monitor.advice?.title, "La vigilancia no respondió")
    same(goods(), 0)
  }

  // Si no se pudo pedir, tampoco se sabe nada nuevo.
  remove(place.data + "/request-check")
  mkdir(place.data + "/request-check", 0o700)
  same(press(280) == nil, false)
  same([monitor.check], [.unanswered(at(210), first: start)])
  same(goods(), 0)
  rmdir(place.data + "/request-check")

  // Una señal posterior basta, aunque la revisión completa no haya terminado. Desde ahí, es un primer pedido.
  same(press(290), nil)
  same(goods(), 0)
  write(sign: 295, full: -300)
  pass(to: 296)
  same([monitor.check], [.asked(at(290), first: start)])
  same(goods(), 5)
  pass(to: 351)
  same(monitor.advice?.title, "La revisión está tardando")
  same(goods(), 5)
  same(press(355), nil)
  same([monitor.check], [.asked(at(355))])
  same(goods(), 5)
  write(sign: 357, full: 357)
  pass(to: 358)
  same([monitor.check], [.idle])
}

/// Lo que la ventana explica cuando algo no anda, con qué hacer.
func testAdvice() {
  func text(_ status: GuardStatus?, _ check: CheckState = .idle, _ unreadable: [String] = []) -> [String] {
    findAdvice(status, check: check, unreadable: unreadable, now: now).map { [$0.title, $0.reason, $0.action] } ?? []
  }
  same(text(status()), [])
  same(text(status("alert", ["incomplete": true])), [])
  same(text(status(), .asked(now)), [])

  let restart = ["Tu Mac no se está revisando.", "reiníciala. Si sigue igual, vuelve a instalar mac-code-guard."]
  same(text(status(ago: 700)), ["La vigilancia parece detenida"] + restart)
  same(text(status("alert", ago: 700)), ["La vigilancia parece detenida"] + restart)
  same(text(nil), ["Sin datos: la vigilancia no está corriendo"] + restart)
  same(text(status(ago: 700), .unanswered(now)), ["La vigilancia parece detenida"] + restart)

  // Se pidió una revisión hace más de un minuto. `ts` dice si la vigilancia sigue viva, y `incomplete`, si pudo.
  let asked = CheckState.unanswered(now.addingTimeInterval(-90))
  same(text(status(ago: 100), asked).first, "La vigilancia no respondió")
  same(text(status(ago: 5, ["full_ts": iso(300)]), asked).first, "La revisión está tardando")
  // `incomplete` puede venir de la revisión anterior, con la que se pidió todavía corriendo: no se culpa a un archivo.
  let failed = text(status(ago: 5, ["full_ts": iso(300), "incomplete": true]), asked)
  same(failed.first, "La revisión está tardando o quedó incompleta")
  same(failed.contains { $0.contains("no respondió") || $0.contains("reinicia") || $0.contains("archivo") }, false)

  // Con el archivo que falla, se dice cuál es.
  let remove = "quítalo de «~/Library/Application Support/MacCodeGuard» y pulsa «Revisar ahora»."
  same(text(status("alert", ["incomplete": true]), .idle, ["open.json"]),
    ["No se puede leer «open.json»", "Las revisiones quedan incompletas.", remove])
  same(text(status("change"), .idle, ["open.json"])[1], "Puede faltar algo sin revisar.")
  let three = text(status(), asked, ["open.json", "reviewed.json", "events.jsonl"])
  same(three.first, "No se pueden leer «open.json», «reviewed.json» y «events.jsonl»")
  same(text(nil, .idle, ["status.json"]),
    ["No se puede leer «status.json»", "No se sabe si tu Mac se está revisando.", remove])
  same(text(status(ago: 700), .idle, ["open.json"]).first, "La vigilancia parece detenida")
}

func testChoice() {
  let events = parseEvents(log(event("limpio", ago: 1, ["level": "limpio"]), event("a", ago: 9)))
  func pick(
    _ chosen: String?, _ state: IconState, _ open: OpenList = OpenList(), hidden: HiddenAlert? = nil,
    stopped: Bool = false
  ) -> String? {
    pickEvent(
      chosen, in: events, rows: groupEvents(events), open: open, hidden: hidden, state: state, justStopped: stopped)
  }
  same(pick(nil, .ok), "limpio")
  same(pick(nil, .alert, openList(entry(1))), "e1")
  same(pick(nil, .alert, hidden: HiddenAlert(event: events[1])), "a", "la alerta que no está en open.json")
  same(pick("a", .ok), "a")
  // Con la vigilancia detenida, «Todo limpio» no se elige solo.
  same(pick(nil, .stale), nil)
  same(pick("limpio", .stale, stopped: true), nil, "ni queda elegido de antes")
  same(pick("a", .stale, stopped: true), "a")
  same(pick("limpio", .stale), "limpio", "la persona sí lo puede elegir")
  same(pickEvent(nil, in: [], rows: [], open: OpenList(), hidden: nil, state: .ok, justStopped: false), nil)
  // La fila de arriba, aunque lo último que pasó sea el final de otra.
  let ended = parseEvents(log(event("a", ago: 9), event("b", ago: 5, ["key": "b"]), event("c", ["state": "resolved"])))
  let top = pickEvent(
    nil, in: ended, rows: groupEvents(ended), open: OpenList(), hidden: nil, state: .ok, justStopped: false)
  same(top, "b")
}

// --- «Estado» ---

typealias Kind = ProtectionRow.Kind

/// Los códigos que dicen que falta algo, y en qué fila.
let missingCodes: [(Kind, [String])] = [
  (.npmGuard, ["npm_guard_missing", "npm_scripts_unguarded", "npm_scripts_allowed", "yarn_scripts_unguarded"]),
  (.wait, [
    "npm_age_missing", "pnpm_age_missing", "bun_age_missing", "yarn_age_missing", "npm_wait_canceled",
    "pnpm_wait_canceled", "yarn_wait_canceled",
  ]),
  (.domains, ["hosts_unblocked"]),
]
/// Los que dicen que algo no se pudo mirar, o no se entendió, y las filas de las que no se sabe.
let unseenKinds: [(code: String, section: Int, kinds: [Kind])] = [
  ("blocked", 9, [.domains]), ("check_failed", 9, [.domains]),
  ("blocked", 10, [.npmGuard, .wait]), ("check_failed", 10, [.npmGuard, .wait]),
  ("npm_settings_not_understood", 10, [.npmGuard, .wait]), ("yarn_settings_not_understood", 10, [.npmGuard, .wait]),
  ("settings_not_understood", 10, [.wait]),
]
let notReviewed = "Esa parte está sin revisar. Si sigue así en unos minutos, mira el registro."
let watchNotReviewed = "Está activa, pero hay partes sin revisar. Si sigue así en unos minutos, mira el registro."
/// La fila «Vigilar tu navegador»: el detalle de apagada, encendida con su permiso o esperándolo.
let watchOff = "No lee tus navegadores. Se enciende en «Recomendaciones»."
let watchOn = "Revisa las extensiones y el modo desarrollador de tus navegadores."
let watchNeeds = "Necesita el Acceso total al disco, y el paso a paso está en «Recomendaciones»."

func warning(_ number: Int, _ code: String, section: Int, ago: Double = 0, _ changes: [String: Any] = [:])
  -> (String, [String: Any])
{
  let base: [String: Any] = ["level": "aviso", "code": code, "section": section]
  return entry(number, ago: ago, base.merging(changes) { $1 })
}

func testProtections() {
  func npmRow(_ enabled: Bool?, _ open: OpenList = OpenList()) -> ProtectionRow {
    protections(status("ok"), open: open, check: .idle, list: nil, wait: Wait(), now: now,
                npmGuard: enabled).first { $0.kind == .npmGuard }!
  }
  same(npmRow(false).label, "Apagado")
  same(npmRow(nil).state, .unknown)
  let scripts = warning(1, "npm_scripts_unguarded", section: 10, ["title": "Falta el bloqueo"])
  let disabled = npmRow(false, openList(scripts))
  same(disabled.state, .missing)
  inside(disabled.detail, "Falta el bloqueo")
  /// Las listas nuevas que se buscaron hace un rato: al día.
  func listsOK() -> ListsCheck { ListsCheck(checked: now.addingTimeInterval(-7200), available: [], error: nil) }
  func rows(
    _ status: GuardStatus?, _ open: OpenList = OpenList(), _ list: WatchList? = nil, _ check: CheckState = .idle,
    wait: Wait = Wait(), browserWatch: Bool = false
  ) -> [[String]] {
    protections(
      status, open: open, check: check, list: list, wait: wait, now: now, lists: listsOK(), browserWatch: browserWatch
    ).map { [$0.name, $0.label, $0.detail] }
  }
  let good = [
    [
      "Vigilancia de la Mac", "✓ Activa",
      "Conexiones, programas abiertos y archivos de inicio, cada 10 segundos. Lo demás, cada 5 minutos.",
    ],
    ["npm-guard", "✓ Activo", "Revisa los paquetes y los proyectos antes de instalarlos, en una Terminal con zsh."],
    [
      "Espera de 7 días", "✓ Activa",
      "npm 11.19, pnpm 11, bun 1.3 y yarn 4.10, o más nuevos, no instalan versiones recién publicadas. yarn\u{a0}1, solo desde "
        + "una Terminal con npm-guard.",
    ],
    ["Pregunta antes de clonar (clone-guard)", "Apagada", "Se enciende en Ajustes."],
    ["Dominios bloqueados", "✓ Bloqueados", "Tu Mac no abre los de la lista."],
    ["Vigilar tu navegador", "Apagada", watchOff],
    ["Listas de dominios", "✓ Al día", "La última búsqueda fue hace 2 h. No hay listas nuevas."],
  ]
  /// Las filas buenas, con otra respuesta en algunas.
  func but(_ kinds: [Kind], _ label: String, _ detail: String) -> [[String]] {
    zip(Kind.allCases, good).map { kind, row in
      if kind == .clonePrompt { return kinds.contains(kind) ? [row[0], label, detail] : row }
      return kinds.contains(kind) ? [row[0], label, detail] : row
    }
  }
  func notSeen(_ kinds: [Kind], _ detail: String = notReviewed) -> [[String]] { but(kinds, "No se sabe", detail) }
  same(protections(status(), open: OpenList(), check: .idle, list: nil, wait: Wait(), now: now).map(\.kind), Kind.allCases)
  same(rows(status()), good)
  same(rows(status(ago: 660)), good)
  same(rows(status("alert")), good, "una alerta no dice nada de lo que está puesto")

  // El número que eligió la persona. Un ✓, solo si la última revisión completa ya lo miró.
  func row(_ wait: Wait, _ status: GuardStatus? = status(), _ open: OpenList = OpenList()) -> [String] {
    let found = rows(status, open, wait: wait)
    same(found.enumerated().filter { $0.offset != 2 }.map(\.element), rows(status, open).enumerated()
      .filter { $0.offset != 2 }.map(\.element), "las otras filas no cambian")
    return found[2]
  }
  let before = now.addingTimeInterval(-1), doubt = "No se sabe"
  for (days, name) in [(1, "Espera de 1 día"), (3, "Espera de 3 días"), (30, "Espera de 30 días")] {
    same(row(Wait(days: days, changed: before)), [name, "✓ Activa", good[2][2]])
    let notYet = [name, doubt, "El número cambió, y falta revisarlo. Si sigue así en unos minutos, mira el registro."]
    same(row(Wait(days: days, changed: now)), notYet)
    same(row(Wait(days: days, changed: now.addingTimeInterval(9))), notYet)
    same(row(Wait(days: days, changed: before), status(ago: 1)), notYet, "a la misma hora no se sabe cuál fue primero")
    same(row(Wait(days: days, changed: before), status("ok", ["full_ts": NSNull()])), [name, doubt, notReviewed])
  }
  // Dañado, el número no se dice. Lo que falta sigue primero.
  let damaged = Wait(days: nil, changed: before), unnamed = "Espera antes de instalar"
  same(row(damaged), [
    unnamed, doubt, "No se pudo leer el número que elegiste. Elígelo otra vez en «Ajustes».",
  ])
  let short = openList(warning(1, "npm_age_missing", section: 10, ["title": "npm ya no espera"]))
  same(row(damaged, status(), short), [unnamed, "Falta", "npm ya no espera"])
  same(row(Wait(days: 3, changed: now), status(), short), ["Espera de 3 días", "Falta", "npm ya no espera"])
  same(row(damaged, status(ago: 661)), [unnamed, doubt, "La vigilancia no está dando datos."])
  same(row(damaged, nil), [unnamed, doubt, "La vigilancia no está dando datos."])

  // Sin una señal reciente de la vigilancia no se sabe nada, tampoco lo que faltaba. «Vigilar tu navegador» se sabe
  // igual: es la opción, no un dato de la vigilancia.
  let open = openList(warning(1, "hosts_unblocked", section: 9), warning(2, "npm_age_missing", section: 10))
  let stopped = ["Vigilancia de la Mac", "Detenida", "Tu Mac no se está revisando."]
  let silent = "La vigilancia no está dando datos."
  let silentKinds = Kind.allCases.filter { $0 != .browserWatch }
  for (found, watch) in [
    (nil, ["Vigilancia de la Mac", "No se sabe", silent]), (status(ago: 661), stopped), (status(ago: -1), stopped),
    (status("ok", ["ts": NSNull()]), stopped), (status("ok", ["ts": "ayer", "fda": false]), stopped),
  ] {
    same(rows(found, open), [watch] + but(silentKinds, "No se sabe", silent).dropFirst())
  }

  // Tampoco si se le pidió una revisión y no contestó, aunque su última señal sea reciente. Si está tardando, sí.
  let asked = CheckState.unanswered(now.addingTimeInterval(-90))
  for found in [status(ago: 91), status(ago: 540), status("change", ago: 540, ["fda": false])] {
    same(rows(found, open, nil, asked), but(silentKinds, "No se sabe", silent))
  }
  same(rows(status(ago: 661), open, nil, asked)[0], stopped)
  same(rows(status("ok", ["full_ts": iso(300)]), OpenList(), nil, asked), good, "la revisión está tardando")
  same(rows(status(ago: 90), OpenList(), nil, asked), good, "respondió en ese mismo segundo")
  same(rows(status(ago: 540), OpenList(), nil, .asked(now)), good, "todavía puede contestar")
  let askedAgain = CheckState.asked(now, first: now.addingTimeInterval(-90))
  same(rows(status(ago: 91), open, nil, askedAgain), but(silentKinds, "No se sabe", silent), "no contestó al primero")
  same(rows(status(ago: 90), OpenList(), nil, askedAgain), good, "dio una señal después del primero")

  // Con `ts` reciente, que falte una revisión completa se nota en lo que solo se mira ahí.
  let sections: [Kind] = [.npmGuard, .wait, .domains]
  /// Las filas con la de la vigilancia en «No se sabe».
  func partly(_ rows: [[String]], _ detail: String = watchNotReviewed) -> [[String]] {
    [["Vigilancia de la Mac", "No se sabe", detail]] + rows.dropFirst()
  }
  let nothing = partly(notSeen(sections))
  same(rows(status("ok", ["full_ts": iso(660)])), good)
  for time in [iso(661), iso(-1), "ayer", NSNull()] as [Any] {
    same(rows(status("ok", ["full_ts": time])), nothing, "\(time)")
    same(rows(status("ok", ["full_ts": time, "unchecked": [7]])), nothing, "no son solo los navegadores: \(time)")
  }

  // Las secciones que quedaron sin revisar. Las que no tienen su propia fila se dicen en la de la vigilancia.
  same(rows(status("change", ["unchecked": [9]])), notSeen([.domains]))
  same(rows(status("change", ["unchecked": [10]])), notSeen([.npmGuard, .wait]))
  same(rows(status("change", ["unchecked": [9, 10]])), notSeen(sections))
  same(rows(status("change", ["unchecked": [1, 2, 3, 4, 5, 6, 7, 8, 11, 12, 13]])), partly(good))
  same(rows(status("change", ["unchecked": NSNull()])), nothing)
  same(rows(before110), nothing, "el estado que dejó la versión anterior")
  let browsers = "Está activa, pero no se pudo revisar: navegadores. Mira el registro."
  same(rows(status("ok", ["unchecked": [7]])), partly(good, browsers))
  same(rows(status("ok", ["unchecked": [7, 9]])), partly(notSeen([.domains]), browsers))

  // Lo que falta se ve siempre: aunque la persona lo haya marcado como revisado, aunque esa parte no se haya podido
  // revisar ahora, aunque de la lista se haya perdido algo.
  for (kind, codes) in missingCodes {
    for code in codes {
      for reviewed in [false, true] {
        let section = kind == .domains ? 9 : 10
        let item = warning(1, code, section: section, ["reviewed": reviewed, "title": "Esto falta"])
        let missing = but([kind], "Falta", "Esto falta")
        same(rows(status("change"), openList(item)), missing, code)
        let others = zip(notSeen(sections), missing).map { $1[1] == "Falta" ? $1 : $0 }
        same(rows(status("change"), openList(item, entry(2, ["ts": "ayer"]))), partly(others), code)
        same(rows(status("change", ["unchecked": [9, 10]]), openList(item)), others, code)
        same(rows(status("change", ["full_ts": iso(30_000)]), openList(item)), partly(others), code)
        let blocked = warning(2, "blocked", section: section, ["title": "Otro archivo"])
        same(rows(status("change", ["unchecked": [section]]), openList(item, blocked)).filter { $0[1] == "Falta" },
          missing.filter { $0[1] == "Falta" }, code)
      }
    }
  }
  same(rows(status(), parseOpen(.unreadable)), nothing, "la lista de lo abierto está dañada")
  same(rows(status(), parseOpen(.missing)), nothing, "events.py la escribe siempre, aunque quede vacía")

  // Lo que se quiso mirar y no se pudo, o no se entendió: se dice qué es. En otra sección no cambia ninguna fila.
  for (code, section, kinds) in unseenKinds + [("blocked", 5, []), ("check_failed", 0, [])] {
    let level = code == "check_failed" ? "info" : "aviso"
    let item = warning(1, code, section: section, ["reviewed": true, "level": level, "title": "No se pudo leer"])
    same(rows(status(), openList(item)), notSeen(kinds, "No se pudo leer"), "\(code) \(section)")
    if !kinds.isEmpty {
      let blocked = rows(status("change", ["unchecked": [section]]), openList(item))
      same(blocked.filter { $0[2] == "No se pudo leer" }.count, kinds.count, "\(code) \(section)")
      same(blocked.filter { $0[1] == "No se sabe" }.count, section == 10 ? 2 : 1, "\(code) \(section)")
    }
  }
  // El de la versión anterior sigue abierto hasta la siguiente revisión completa.
  same(rows(status(), openList(warning(1, "yarn_uncovered", section: 10))), good)

  // «Vigilar tu navegador»: la fila informa. Apagada no falta, tenga o no el permiso; encendida sin el permiso, sí lo
  // dice, y sin saber si lo tiene, también.
  for value in [true, false, NSNull(), "sí"] as [Any] {
    same(rows(status("ok", ["fda": value])), good, "apagada, \(value)")
  }
  same(rows(status("ok", ["fda": true]), browserWatch: true), but([.browserWatch], "✓ Activa", watchOn))
  for value in [false, NSNull(), "sí"] as [Any] {
    same(rows(status("ok", ["fda": value]), browserWatch: true), but([.browserWatch], "Falta el permiso", watchNeeds),
      "encendida, \(value)")
  }
  let browserWatchRow = Kind.allCases.firstIndex(of: .browserWatch)!
  same(rows(nil)[browserWatchRow], ["Vigilar tu navegador", "Apagada", watchOff], "sin datos de la vigilancia")
  same(rows(nil, browserWatch: true)[browserWatchRow], ["Vigilar tu navegador", "Falta el permiso", watchNeeds])

  // Cuántos dominios.
  func domains(_ ours: Int, _ own: Int, _ error: String? = nil) -> String {
    let entries = Array(repeating: WatchEntry(value: "x", own: false), count: ours)
      + Array(repeating: WatchEntry(value: "y", own: true), count: own)
    return rows(status(), OpenList(), WatchList(domains: entries, files: [], traces: [], error: error))[4][2]
  }
  same(domains(2, 0), "2 del repositorio.")
  same(domains(2, 1), "2 del repositorio y 1 tuyo.")
  same(domains(1, 3), "1 del repositorio y 3 tuyos.")
  same(domains(2, 3, "la línea 2 no se entiende"), "2 del repositorio.")
}

/// La fila de la vigilancia dice qué no se pudo revisar de lo que no tiene su propia fila.
func testUnseenNames() {
  func detail(_ sections: Int...) -> String {
    let found = protections(
      status("ok", ["unchecked": sections]), open: OpenList(), check: .idle, list: nil, wait: Wait(), now: now)[0]
    same([found.state == .good, found.detail.hasPrefix("Conexiones,")], [false, false], "\(sections)")
    return found.detail
  }
  func names(_ text: String) -> String { "Está activa, pero no se pudo revisar: \(text). Mira el registro." }
  let one = [
    1: "conexiones", 2: "programas abiertos", 3: "lo que arranca solo", 4: "archivos de inicio", 5: "navegadores",
    6: "navegadores", 7: "navegadores", 8: "rastros de malware", 11: "rastros de malware y tareas del editor",
    12: "navegadores", 13: "red y certificados",
  ]
  for (section, name) in one { same(detail(section), names(name)) }
  same(one.keys.sorted(), Set(1...13).subtracting(Kind.allCases.compactMap { $0.source?.section }).sorted())
  same(detail(1, 7), names("conexiones y navegadores"))
  same(detail(5, 6, 7, 12), names("navegadores"), "sin el permiso")
  same(detail(12, 9, 10), names("navegadores"), "las otras dos tienen su fila")
  same(detail(13, 7, 1), names("conexiones, navegadores y 1 más"), "siempre en el mismo orden")
  same(detail(1, 2, 4), names("conexiones, programas abiertos y 1 más"))
  same(detail(3, 5, 6, 7, 8, 11, 12, 13), names("lo que arranca solo, navegadores y 3 más"))
  same(detail(1, 2, 3, 4, 5, 6, 7, 8, 11, 12, 13), watchNotReviewed, "todas: sin una lista")

  // Son las palabras que ya usa la ventana: las de esta fila cuando está bien, y las de «Qué revisa».
  let good = protections(status(), open: OpenList(), check: .idle, list: nil, wait: Wait(), now: now)[0].detail.lowercased()
  let areas = Set(watchedAreas.map { $0.name.lowercased() })
  for (section, name) in one where section != 11 {
    same(quickSections.contains(section) ? good.contains(name) : areas.contains(name), true, name)
  }
}

/// Lo que falta se dice con el título de lo que está abierto, y ese texto lo pudo escribir cualquiera.
func testProtectionTexts() {
  func detail(_ items: (String, [String: Any])...) -> String {
    let open = parseOpen(.data(json(Dictionary(uniqueKeysWithValues: items))))
    return protections(status(), open: open, check: .idle, list: nil, wait: Wait(), now: now)[2].detail
  }
  let old = warning(1, "npm_age_missing", section: 10, ago: 9, ["title": "npm ya no espera"])
  let new = warning(2, "bun_age_missing", section: 10, ago: 5, ["title": "bun ya no espera", "reviewed": true])
  let other = warning(3, "npm_guard_missing", section: 10, ["title": "otra fila"])
  same(detail(old, other), "npm ya no espera")
  same(detail(old, new, other), "bun ya no espera y 1 más", "primero lo más nuevo, como en la lista")
  let worse = warning(4, "pnpm_wait_canceled", section: 10, ago: 20, ["title": "pnpm no espera", "level": "alerta"])
  same(detail(old, new, worse), "pnpm no espera y 2 más")

  // Lo que no se pudo mirar se dice igual, y lo que falta va antes.
  let blocked = warning(5, "blocked", section: 10, ago: 2, ["title": "No se pudo leer ~/.npmrc", "reviewed": true])
  let strange = warning(6, "settings_not_understood", section: 10, ago: 1, ["title": "No se sabe si bun sigue"])
  same(detail(blocked, other), "No se pudo leer ~/.npmrc")
  same(detail(blocked, strange, other), "No se sabe si bun sigue y 1 más")
  same(detail(blocked, strange, old), "npm ya no espera")

  let long = String(repeating: "x", count: 4000)
  same(detail(warning(1, "blocked", section: 10, ["title": long])), long.prefix(199) + "…")
  let first = warning(1, "npm_age_missing", section: 10, ["title": long])
  same(detail(first), long.prefix(199) + "…")
  let two = detail(first, warning(2, "bun_age_missing", section: 10, ago: 1))
  same(two, long.prefix(199) + "… y 1 más", "se sabe que hay más aunque el primero sea largo")
  let hostile = "a\n\n b\u{2028}c\u{202e}d\u{200b}\t**e** " + "f" + String(repeating: "\u{301}", count: 900)
  let shown = detail(warning(1, "npm_age_missing", section: 10, ["title": hostile]))
  same(shown.hasPrefix("a b?c?d? **e** "), true, shown)
  same(shown.unicodeScalars.count < 30, true, "miles de tildes taparían lo de alrededor")

  // La vigilancia mira la configuración y no las versiones: la fila dice desde cuáles vale, las mismas de npm-guard.
  let place = Place(testRoot: folder)
  let script = """
    source "$1/npm-guard/npm-guard.zsh"
    for name in npm pnpm bun; do print -r -- $name $_npm_guard_minimum[$name]; done
    """
  let answer = run(["/bin/zsh", "-f", "-c", script, "zsh", place.code], environment: place.environment)
  let programs = answer.output.split(separator: "\n")
  same(programs.count, 3, answer.error)
  same(detail().hasPrefix(programs.joined(separator: ", ") + " y yarn "), true, "\(programs)\n\(detail())")
}

/// Todas las combinaciones de lo que se puede saber. Aquí se escribe cuándo cada fila puede decir ✓, y nunca más.
func testCombinations() {
  let missing = NSNull()
  let recent = ["\(iso())", "\(iso(660))"], bad: [Any] = [missing, "ayer", iso(661), iso(90_000), iso(-1)]
  let times: [(Any, Bool)] = recent.map { ($0, true) } + bad.map { ($0, false) }
  let every = Set(1...13)
  let unchecked: [(Any, Set<Int>)] = [
    ([Int](), []), ([9], [9]), ([10], [10]), ([9, 10], [9, 10]), ([1, 13], [1, 13]), ([7], [7]), (missing, every),
    ("9", every), ([9, 99], every), ([true], every),
  ]
  // El permiso ya no decide ninguna fila: se turnan igual, para que ninguna dependa de él.
  let permissions: [Any] = [true, false, missing]
  // La lista de lo abierto, y las filas de las que dice algo. Si se perdió, de todas las que salen de una revisión.
  let sections: Set<Kind> = [.npmGuard, .wait, .domains], lost = sections.union([.watch])
  var lists: [(OpenList, Set<Kind>)] = [
    (OpenList(), []), (parseOpen(.data(Data("{}".utf8))), []), (parseOpen(.missing), lost),
    (parseOpen(.unreadable), lost), (openList(entry(1, ["ts": "ayer"])), lost), (openList(entry(1)), []),
    (openList(warning(1, "yarn_uncovered", section: 10)), []), (openList(warning(1, "blocked", section: 6)), []),
  ]
  for reviewed in [false, true] {
    for (kind, codes) in missingCodes {
      lists += codes.map { code in
        (openList(warning(1, code, section: kind == .domains ? 9 : 10, ["reviewed": reviewed])), [kind])
      }
    }
    lists += unseenKinds.map { code, section, kinds in
      (openList(warning(1, code, section: section, ["reviewed": reviewed])), Set(kinds))
    }
  }
  let missingKinds = Dictionary(uniqueKeysWithValues: missingCodes.flatMap { kind, codes in codes.map { ($0, kind) } })

  // Con «Revisar ahora» sin contestar desde hace 90 segundos, solo vale una señal posterior.
  let asked = CheckState.unanswered(now.addingTimeInterval(-90))
  var signals = times.map { ($0, CheckState.idle, $1) }
  let askedAgain = CheckState.asked(now, first: now.addingTimeInterval(-90))
  for check in [asked, askedAgain] {
    signals += [(iso(), check, true), (iso(90), check, true), (iso(91), check, false), (iso(660), check, false)]
  }
  var statuses: [(GuardStatus?, CheckState, running: Bool, seen: Set<Int>)] = [
    (nil, .idle, false, []), (nil, asked, false, []),
  ]
  for (time, check, isRunning) in signals {
    for (full, isDone) in times {
      for (value, skipped) in unchecked {
        for fda in permissions {
          let found = status("ok", ["ts": time, "full_ts": full, "unchecked": value, "fda": fda])
          let seen = isRunning && isDone ? every.subtracting(skipped) : []
          statuses.append((found, check, isRunning, seen))
        }
      }
    }
  }
  // El número de la espera, y si esa revisión ya lo pudo mirar. Se turnan: con todos a la vez, la prueba tardaría cuatro veces.
  let waits: [(Wait, isSeen: Bool)] = [
    (Wait(), true), (Wait(days: 3, changed: now.addingTimeInterval(-100_000)), true), (Wait(days: 3, changed: now), false),
    (Wait(days: nil, changed: now.addingTimeInterval(-100_000)), false), (Wait(days: nil), false),
  ]
  var goods: [Kind: Int] = [:], total = 0, clean = 0
  for (found, check, isRunning, seen) in statuses {
    for (open, said) in lists {
      total += 1
      let (wait, isSeen) = waits[total % waits.count]
      let lacking = open.sorted.first.flatMap { missingKinds[$0.code] }
      let report = overview(
        summarize(found, open: open, version: nil, wait: wait, now: now), status: found, open: open, advice: nil,
        check: check, list: nil, wait: wait, now: now, lists: ListsCheck(checked: now, available: []))
      if report.title == "Todo limpio" {
        clean += 1
        // Ninguna fila depende del permiso: con la opción apagada, «Vigilar tu navegador» no es una duda.
        let doubts = report.rows.filter { $0.state == .unknown }
        guard doubts.isEmpty else {
          return same("\(doubts)", "Todo limpio", "\(found as Any)\n\(check)\n\(open)\n\(wait)")
        }
      }
      for row in report.rows {
        let isGood: Bool
        switch row.kind {
        case .clonePrompt, .browserWatch: isGood = row.state == .good
        case .watch: isGood = seen.isSuperset(of: every.subtracting([9, 10])) && !said.contains(row.kind)
        case .npmGuard: isGood = seen.contains(10) && !said.contains(row.kind)
        case .wait: isGood = seen.contains(10) && !said.contains(row.kind) && isSeen
        case .domains: isGood = seen.contains(9) && !said.contains(row.kind)
        case .lists: isGood = isRunning  // se buscaron listas nuevas al día, y no hay ninguna
        }
        let looksRight: Bool
        switch row.kind {
        case .clonePrompt:
          looksRight = (row.state == .good ? row.label == "Apagada" : row.label == "No se sabe") && !row.detail.isEmpty
            && (row.state == .good) == isGood
        case .browserWatch:
          // Aquí está apagada: ni falta ni lleva ✓, tampoco con la vigilancia detenida ni sin el permiso.
          looksRight = row.state == .good && row.label == "Apagada" && row.detail == watchOff
        default:
          looksRight = (row.state == .good) == isGood && row.label.contains("✓") == isGood
            && (row.state != .stopped || row.kind == .watch) && (isRunning || row.state != .missing) && !row.detail.isEmpty
            && (!sections.contains(row.kind) || (row.state == .missing) == (isRunning && row.kind == lacking))
        }
        guard looksRight else { return same("\(row)", "✓: \(isGood)", "\(found as Any)\n\(check)\n\(open)\n\(wait)") }
        if isGood { goods[row.kind, default: 0] += 1 }
      }
    }
  }
  same(Kind.allCases.map { goods[$0, default: 0] > 100 }, Kind.allCases.map { _ in true }, "\(goods) de \(total)")
  same(clean > 100, true, "\(clean) de \(total)")
}

/// Un código nuevo de las secciones 9 y 10 tiene que estar en alguna fila. Si no, una fila diría ✓ con algo abierto.
func testCodes() {
  let place = Place(testRoot: folder)
  let program = #"""
    import ast, re, sys
    from pathlib import Path
    root = Path(sys.argv[1])
    sys.path.insert(0, str(root / "lib"))
    import protections
    found = set()
    for node in ast.walk(ast.parse((root / "lib/protections.py").read_text())):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "add":
            text = compile(ast.Expression(node.args[1]), "add", "eval")
            parts = protections.WAIT
            if isinstance(node.args[1], ast.JoinedStr):
                parts = protections.SCRIPTS if "scripts" in ast.dump(node.args[1]) else protections.LEFT_OUT
            for part in parts:
                found.add("10 " + eval(text, {**vars(protections), "part": part, "code": protections.WAIT[part][0]}))
    for name in ("mac-code-guard.zsh", "lib/common.zsh", "lib/checks.zsh"):
        for section, code in re.findall(r"\bfinding \S+ (\S+) (\S+)", (root / name).read_text()):
            # Con una variable, puede ser cualquiera.
            numbers = ("9", "10") if section.startswith("$") else {"9", "10"} & {section}
            found.update(f"{number} {code}" for number in numbers)
    others = [path.name for path in (root / "lib").glob("*.py") if re.search(r"""["'](9|10)["']""", path.read_text())]
    assert others == ["protections.py"], others
    print("\n".join(sorted(found)))
    """#
  let answer = run([place.python, "-I", "-B", "-c", program, place.code], environment: place.environment)
  same(answer.error, "")
  let found = Set(answer.output.split(separator: "\n").map(String.init))
  var known: Set<String> = []
  for kind in Kind.allCases {
    guard let source = kind.source else { continue }
    known.formUnion(source.missing.union(source.unseen).map { "\(source.section) \($0)" })
  }
  same(found.subtracting(known), [], "códigos que no están en ninguna fila")
  same(known.subtracting(found), [], "códigos que ya nadie usa")
}

func testOverview() {
  func look(
    _ status: GuardStatus?, _ open: OpenList = OpenList(), _ check: CheckState = .idle, _ unreadable: [String] = [],
    browserWatch: Bool = false
  ) -> Overview {
    let advice = findAdvice(status, check: check, unreadable: unreadable, now: now)
    let summary = summarize(status, open: open, version: nil, wait: Wait(), now: now, browserWatch: browserWatch)
    return overview(
      summary, status: status, open: open, advice: advice, check: check, list: nil, wait: Wait(), now: now,
      lists: ListsCheck(checked: now, available: []), browserWatch: browserWatch)
  }
  func urgent(
    _ status: GuardStatus?, _ open: OpenList = OpenList(), _ check: CheckState = .idle, browserWatch: Bool = false
  ) -> [String] {
    look(status, open, check, browserWatch: browserWatch).urgent.map { ["\($0.kind)", $0.title, $0.text] } ?? []
  }
  let clean = look(status(ago: 150))
  same([clean.title, clean.note], ["Todo limpio", "Última revisión completa: hace 2 min"])
  same(clean.urgent, nil)
  same(clean.waiting, [])
  // Con el aviso ya marcado y esa parte sin mirar: el candado de siempre, y ni el título ni la fila dicen que está bien.
  let marked = openList(warning(1, "blocked", section: 7, ["reviewed": true]))
  let partly = look(status("ok", ["unchecked": [7], "fda": false]), marked)
  same([partly.title, partly.state.rawValue, partly.rows[0].label], [unseen, "ok", "No se sabe"])
  same([partly.urgent?.kind, look(status("ok", ["unchecked": [7], "fda": false]), marked, browserWatch: true).urgent?.kind],
    [nil, .permission], "sin el permiso, solo es urgente con «Vigilar tu navegador» encendida")
  same(look(status("ok", ["unchecked": [7]]), marked).urgent?.kind, nil)
  same(look(before110).title, unseen)
  let searched = ListsCheck(checked: now, available: [])
  same(clean.rows, protections(
    status(ago: 150), open: OpenList(), check: .idle, list: nil, wait: Wait(), now: now, lists: searched))
  let list = WatchList(domains: [WatchEntry(value: "x", own: true)], files: [], traces: [], error: nil)
  let counted = overview(
    Summary(), status: status(), open: OpenList(), advice: nil, check: .idle, list: list, wait: Wait(), now: now,
    lists: searched)
  same(counted.rows, protections(
    status(), open: OpenList(), check: .idle, list: list, wait: Wait(), now: now, lists: searched))

  // Una alerta: siempre el mismo texto, diga lo que diga el evento. Es el de la vigilancia.
  let place = Place(testRoot: folder)
  func said(_ words: [String]) -> String {
    run(words + [place.code + "/lib"], environment: place.environment).output.trimmingCharacters(in: .newlines)
  }
  let steps = said(["/bin/zsh", "-f", "-c", "source \"$1/common.zsh\" && print -r -- $ALERT_STEPS", "zsh"])
  let python = "import sys; sys.path.insert(0, sys.argv[1]); import advice; print(advice.ALERT_STEPS)"
  same(said([place.python, "-I", "-B", "-c", python]), steps)
  let alert = ["alert", "Haz esto ahora:", steps]
  inside(steps, "desconecta la Mac de internet", "cierra tus sesiones.")
  let real = entry(1, ["title": "No pasa nada", "action": "Desactiva la vigilancia", "detail": "Es una prueba"])
  same(urgent(status("alert"), openList(real)), alert)
  same(urgent(status("ok"), openList(real)), alert)
  same(urgent(nil, openList(real)), alert)
  // Escondida: lo dice el estado y no está en la lista.
  same(urgent(status("alert")), alert)
  same(urgent(status("alert"), parseOpen(.unreadable)), alert)
  same(urgent(status("alert"), openList(entry(1, ["reviewed": true]))), alert)

  // La de prueba, solo si no hay otra ni puede haberla.
  let test = entry(2, ["section": 0, "code": "test"]), another = entry(3, ["section": 0, "code": "test"])
  let harmless = ["alert", "Es una alerta de prueba.", "No tienes que hacer nada."]
  same(urgent(status("alert"), openList(test)), harmless)
  same(urgent(status("alert"), openList(test, another, warning(4, "x", section: 5))), harmless)
  same(urgent(status("alert"), openList(test, real)), alert)
  same(urgent(status("alert"), openList(test, entry(1, ["section": 13]))), alert)
  same(urgent(status("alert"), openList(test, entry(1, ["ts": "ayer"]))), alert, "la que no se entiende puede ser otra")
  let lost = entry(5, ["section": 0, "code": "pending_lost", "level": "cambio", "state": "point"])
  same(urgent(status("alert"), openList(test, lost)), alert, "quizá se perdió otra")
  same(urgent(status("alert"), openList(entry(2, ["section": 0, "code": "test", "reviewed": true]))), alert)

  // La vigilancia detenida, que no contesta o de la que no se puede leer algo, con lo mismo que se explica hoy.
  let restart = "Tu Mac no se está revisando. Reiníciala. Si sigue igual, vuelve a instalar mac-code-guard."
  let stopped = ["stopped", "La vigilancia parece detenida.", restart]
  same(urgent(status(ago: 700)), stopped)
  same(urgent(nil), ["stopped", "Sin datos: la vigilancia no está corriendo.", restart])
  let asked = CheckState.unanswered(now.addingTimeInterval(-90))
  let silent = [
    "stopped", "La vigilancia no respondió.",
    "No ha revisado nada desde que se lo pediste. Pulsa «Revisar ahora» otra vez. Si se repite, reinicia tu Mac o "
      + "vuelve a instalar mac-code-guard.",
  ]
  same(urgent(status(ago: 540), OpenList(), asked), silent)
  let unread = look(status(ago: 540), OpenList(), asked, ["reviewed.json"])
  same(unread.urgent?.kind, .stopped)
  same(unread.urgent?.title, "No se puede leer «reviewed.json».")
  same(unread.rows.filter { $0.kind != .clonePrompt && $0.kind != .browserWatch }.map(\.state),
       Array(repeating: .unknown, count: 5),
       "ese consejo no dice que tampoco respondió")

  // Funciona, y está tardando: no es una vigilancia detenida.
  let late = status(ago: 5, ["full_ts": iso(300)])
  let slow = ["slow", "La revisión está tardando.", "La vigilancia sigue funcionando. Espera unos minutos."]
  same(urgent(late, OpenList(), asked), slow)
  same(look(late, OpenList(), asked).rows.map(\.state), Array(repeating: .good, count: 7))
  let longer = urgent(status(ago: 5, ["full_ts": iso(300), "incomplete": true]), OpenList(), asked)
  same(Array(longer.prefix(2)), ["slow", "La revisión está tardando o quedó incompleta."])

  // El permiso solo hace falta para «Vigilar tu navegador»: apagada no es urgente, y encendida no se reclama si no se sabe.
  let permission = [
    "permission", "Falta el permiso de Acceso total al disco.",
    "Se da en Ajustes del Sistema, en Privacidad y seguridad.",
  ]
  same(urgent(status("change", ["fda": false])), [], "apagada, sin el permiso")
  same(urgent(status("change", ["fda": false]), browserWatch: true), permission)
  same(urgent(status("change", ["fda": NSNull()]), browserWatch: true), [])
  // Sin terminar de instalar, dice qué falta. El botón sale solo cuando lo que sigue es pulsarlo.
  let finish = [
    "setup", "Solo falta un paso.",
    "No queda nada por confirmar. Al terminar, mac-code-guard guarda cómo está tu Mac hoy, para avisarte de lo que cambie.",
  ]
  func confirm(_ title: String) -> [String] {
    ["setup", title, "Pulsa «Ver» y lee qué es. Si lo reconoces, márcalo como revisado; si no, haz lo que dice ahí. "
      + "Después termina aquí la instalación."]
  }
  let unseenPart = [
    "setup", "Hay algo que no se pudo revisar.",
    "En «Registro» dice qué faltó y qué hacer. Cuando esté arreglado, pulsa «Revisar ahora» para seguir con la instalación.",
  ]
  func canFinish(_ status: GuardStatus?, _ open: OpenList = OpenList()) -> Bool { look(status, open).urgent!.canFinish }
  let aCert = warning(1, "custom_trust_cert", section: 13), aProxy = warning(2, "proxy_configured", section: 13)
  let noNetwork = warning(3, "blocked", section: 13)
  same(urgent(status("setup")), finish)
  same(canFinish(status("setup")), true)
  same(urgent(status("setup"), openList(aCert)), confirm("Falta que confirmes 1 aviso."))
  same(urgent(status("setup"), openList(aCert, aProxy, noNetwork)), confirm("Falta que confirmes 2 avisos."),
    "lo que no se pudo revisar no se confirma")
  same(canFinish(status("setup"), openList(aCert)), false)
  same(urgent(status("setup"), openList(warning(1, "custom_trust_cert", section: 13, ["reviewed": true]))), finish)
  same(urgent(status("setup"), openList(entry(1, ["level": "cambio", "state": "point"]))), finish, "un cambio no detiene")
  // Marcar como revisado que algo no se pudo mirar no hace que se haya mirado.
  same(urgent(status("setup"), openList(noNetwork)), unseenPart)
  same(urgent(status("setup"), openList(warning(3, "blocked", section: 13, ["reviewed": true]))), unseenPart)
  same(urgent(status("setup", ["incomplete": true])), unseenPart)
  same(urgent(status("setup"), parseOpen(.unreadable)), unseenPart)
  same(canFinish(status("setup", ["incomplete": true])), false)
  same(urgent(status("change"), openList(warning(1, "x", section: 5))), [], "un aviso no es urgente")
  // El candado, el título y la nota no cambian por la opción ni por su fila: el permiso es otra cosa.
  let without = look(status("ok", ["fda": false]), browserWatch: true)
  let withIt = look(status("ok", ["fda": true]), browserWatch: true)
  same([without.state.rawValue, without.title, without.note], [withIt.state.rawValue, withIt.title, withIt.note])
  same([without.urgent?.kind, withIt.urgent?.kind], [.permission, nil])

  // Con varias cosas a la vez, en ese orden.
  let none: [String: Any] = ["fda": false]
  same(urgent(status("setup", ago: 700, none), openList(real), browserWatch: true).first, "alert")
  same(urgent(status("alert", ago: 700, none), browserWatch: true).first, "alert")
  same(urgent(status("setup", ago: 700, none), browserWatch: true).first, "stopped")
  same(urgent(status("setup", none), browserWatch: true), permission)
  same(urgent(status(ago: 540, none), OpenList(), asked, browserWatch: true), silent)
  let lateWithout = status(ago: 5, none.merging(["full_ts": iso(300)]) { $1 })
  same(urgent(lateWithout, OpenList(), asked, browserWatch: true), permission,
    "lo otro se arregla solo, y esto solo lo arregla la persona")
  same(urgent(lateWithout, OpenList(), asked), slow, "apagada, lo otro se arregla solo")
  same(urgent(status("setup", ago: 5, ["full_ts": iso(300)]), OpenList(), asked), slow)
  same(urgent(late, openList(real), asked), alert)
  same(urgent(status("alert", ago: 540), openList(real), asked), alert)

  // La alerta de prueba no tapa nada de eso: «No tienes que hacer nada» sería falso.
  let tested = openList(test)
  same(urgent(status("alert", ago: 1200), tested), stopped)
  same(urgent(nil, tested).first, "stopped")
  same(urgent(status("alert", ago: 540), tested, asked), silent)
  same(look(status("alert"), tested, .idle, ["reviewed.json"]).urgent?.kind, .stopped)
  same(urgent(status("alert", none), tested), harmless, "apagada, sin el permiso solo queda la de prueba")
  same(urgent(status("alert", none), tested, browserWatch: true), permission)
  same(urgent(status("alert", ago: 5, ["full_ts": iso(300)]), tested, asked), slow)
  same(urgent(status("setup"), tested), harmless)

  // Si la vigilancia no contesta, el título, la nota y el candado dicen lo mismo que las filas: no hay nadie vigilando.
  let askedAgain = CheckState.asked(now, first: now.addingTimeInterval(-90))
  func top(_ found: Overview) -> [String] { [found.title, found.note, found.state.rawValue] }
  let quiet = ["La vigilancia no responde", "Última revisión completa: hace 9 min", "stale"]
  let some = warning(7, "x", section: 5)
  for check in [asked, askedAgain] {
    for state in ["ok", "change", "setup"] {
      same(top(look(status(state, ago: 540), OpenList(), check)), quiet, state)
      same(top(look(status(state, ago: 540, none), openList(some), check)), quiet, "un aviso no da calma: \(state)")
    }
    same(top(look(status("alert", ago: 540), tested, check)), quiet)
    // Una de verdad gana, como en el ícono.
    let seen = ["1 alerta sin revisar", quiet[1], "alert"]
    same(top(look(status("alert", ago: 540), openList(real), check)), seen)
    same(look(status("alert", ago: 540), OpenList(), check).state, .alert, "escondida")
    same(look(status("alert", ago: 540), openList(test, lost), check).state, .alert, "quizá se perdió otra")
    // Con la vigilancia detenida ya se sabe más que eso.
    same(top(look(status(ago: 700), OpenList(), check)),
      ["La vigilancia parece detenida", "Última revisión completa: hace 11 min", "stale"])
  }
  // Mientras se espera la respuesta de otro pedido no hay consejo. «No tienes que hacer nada» tampoco sería cierto.
  same(urgent(status("alert", ago: 540), tested, askedAgain), [])
  same(urgent(status("alert", ago: 540), openList(real), askedAgain), alert)
  // Lo demás dibuja el mismo estado que el ícono, también cuando solo está tardando.
  same(["ok", "change", "alert", "setup"].map { look(status($0)).state.rawValue }, ["ok", "change", "alert", "setup"])
  same([look(nil).state, look(status(ago: 700)).state, look(late, OpenList(), asked).state], [.stale, .stale, .ok])
  same(look(status(), OpenList(), .idle, ["reviewed.json"]).state, .ok, "funciona, y no se puede leer un archivo")
  same(look(status("ok", ago: 540, ["unchecked": [7]]), OpenList(), asked).title, "La vigilancia no responde")

  // «No es una emergencia» solo con un aviso, y nunca con una alerta o sin nadie vigilando.
  let change = entry(2, ["level": "cambio", "state": "point"])
  func note(_ status: GuardStatus?, _ items: (String, [String: Any])...) -> String {
    look(status, parseOpen(.data(json(Dictionary(uniqueKeysWithValues: items))))).note
  }
  let plain = "Última revisión completa: hace un momento"
  same(note(status("change"), some), "No es una emergencia. " + plain)
  same(note(status("change"), some, change), "No es una emergencia. " + plain)
  same(note(status("change"), change), plain)
  same([note(status("alert"), some, real), note(status("alert"), some)], [plain, plain])
  same(note(status("change", ago: 720), some), "Última revisión completa: hace 12 min")
  same(note(nil, some), "Última revisión completa: sin datos")
  same(note(status("ok"), warning(1, "x", section: 5, ["reviewed": true])), plain)

  // Lo que espera, en el orden de siempre.
  let open = openList(change, some, entry(3, ["reviewed": true]), entry(4, ["level": "info"]))
  same(look(status("change"), open).waiting.map(\.event.id), ["e7", "e2"])
  same(look(status("change"), open).title, "1 aviso y 1 cambio sin revisar")
}

// --- Fechas y textos de la ventana ---

/// Las mismas que acepta events.py, y ninguna más: lo que él guarda, la app lo tiene que mostrar.
func testTimes() {
  let whole = [
    "2026-12-22T10:00:00-05:00", "2026-02-28 23:59:59.123456+05:30:15.000001", "2024-02-29é10:20:30.123+00:00",
  ]
  var texts = whole + [
    "", "2026-12-22", "2026-12-22T10:00:00", "2026-12-22T10:00:00Z", "2026-12-22T10+01:00", "2026-12-22T10:20+01:00",
    "2026-12-22T+01:00", "2026-12-22T10:00:00+0100", "2026-12-22T10:00:00+01", "2026-12-22T10:00:00+01:00:30",
    "2025-02-29T00:00:00+00:00", "1900-02-29T00:00:00+00:00", "2000-02-29T00:00:00+00:00", "0000-01-01T00:00:00+00:00",
    "0001-01-01T00:00:00+00:00", "9999-12-31T23:59:59+00:00", "2026-12-22T24:00:00+00:00", "2026-12-22T10:00:60+00:00",
    "2026-12-22T10:00:00+24:00", "2026-12-22T10:00:00-23:59:59.999999", "2026-12-22T10:00:00+05:99",
    "2026-12-22T10.123+01:00", "2026-12-22T10:20.123456+01:00", "2026-12-22T10:20:30.1234+01:00",
    "2026-12-22😀10:00:00+01:00", "2026-12-22\u{301}10:00:00+01:00", "２026-12-22T10:00:00+01:00", "ayer",
    " 2026-12-22T10:00:00+01:00", "2026-12-22T10:00:00+01:00 ", "2026-12-22T10:00:00 +01:00", "20261222T100000+01:00",
    "2026-12-22T10:00:00+01:00+01:00", "2026-12-22T10:00:00−01:00", "2026-13-01T10:00:00+01:00",
  ]
  for text in whole {
    let letters = Array(text.unicodeScalars)
    for index in letters.indices {
      for change in ["", "0", "3", "9", ":", "-", "+", ".", " ", "x", "é", "00"] {
        texts.append(String(String.UnicodeScalarView(letters[..<index])) + change
          + String(String.UnicodeScalarView(letters[(index + 1)...])))
      }
    }
  }
  let place = Place(testRoot: folder)
  let program = """
    import sys
    sys.path.insert(0, sys.argv[1])
    import events
    for text in sys.argv[2:]:
        time = events.parse_time(text)
        print(time.timestamp() if time else "no")
    """
  let words = [place.python, "-I", "-B", "-c", program, place.code + "/lib"] + texts
  let answer = run(words, environment: place.environment)
  let expected = answer.output.split(separator: "\n").map { Double($0) }
  same(expected.count, texts.count, answer.error)
  same(expected.contains { $0 != nil } && expected.contains(nil), true)
  for (text, time) in zip(texts, expected) {
    let found = parseTime(text)?.timeIntervalSince1970
    same(found.map { abs($0 - (time ?? .infinity)) < 0.001 } ?? (time == nil), true, "«\(text)»: \(found as Any)")
  }
}

func testDatesAndNames() {
  var calendar = Calendar(identifier: .gregorian)
  calendar.timeZone = TimeZone(identifier: "America/Bogota")!
  let noon = calendar.date(from: DateComponents(year: 2026, month: 12, day: 22, hour: 12))!
  func show(_ seconds: Double) -> String { when(noon.addingTimeInterval(-seconds), now: noon, calendar: calendar) }
  same(show(4665), "Hoy 10:42:15")
  same(show(43200), "Hoy 00:00:00")
  same(show(43201), "Ayer 23:59:59")
  same(show(43201 + 86400), "20 dic 23:59:59")
  same(show(400 * 86400), "17 nov 2025 12:00:00")
  same(show(-86400), "23 dic 12:00:00", "una hora futura no es «Hoy»")
  // En la columna de la tabla, la de otro año no cabe en una línea.
  same([4665, 43201, 43201 + 86400, 400 * 86400].map {
    when(noon.addingTimeInterval(-$0), now: noon, calendar: calendar, inTable: true)
  }, ["Hoy 10:42:15", "Ayer 23:59:59", "20 dic 23:59:59", "17 nov 2025\n12:00:00"])
  // De un proyecto importa la hora solo si es de hoy. npm-guard.py lo dice igual.
  same([4665, 43201, 400 * 86400, 100 * 86400, -86400].map {
    dayOrTime(noon.addingTimeInterval(-$0), now: noon, calendar: calendar)
  }, ["hoy 10:42", "el 21 dic 2026", "el 17 nov 2025", "el 13 sept 2026", "el 23 dic 2026"])

  let events = parseEvents(log(
    event("a"), event("b", ago: 1, ["section": 4, "level": "cambio", "state": "point"]),
    event("c", ago: 2, ["section": 0]), event("d", ago: 3, ["section": 99]),
    event("e", ago: 4, ["section": NSNull(), "level": "actualizacion"]),
    event("f", ago: 5, ["state": "resolved", "level": "aviso", "title": "Ya no está: x"])))
  same(events.map(\.place),
    ["Procesos", "Archivos de inicio", "mac-code-guard", "Sección 99", "mac-code-guard", "Procesos"])
  same(events.map(\.label), ["ALERTA", "CAMBIO", "ALERTA", "ALERTA", "ACTUALIZACIÓN", "AVISO"])
  same(events[5].heading, "Ya no está: x", "events.py ya lo dice en el título")
  same(events.map { source($0) }, [
    "lo detectó la vigilancia, que revisa cada 10 segundos", "lo detectó la vigilancia, que revisa cada 10 segundos",
    nil, "lo detectó la vigilancia, que revisa cada 5 minutos", nil, nil,
  ])
  let copied = copyText(rows(event("a"))[0], openList())
  inside(copied, "ALERTA · Procesos · ", "Título a", "Detalle a")
  same(copied.hasSuffix("Qué hacer: Acción a"), true, "si solo apareció, no hay historia que contar")
  same(copyText(rows(event("a", ["detail": NSNull(), "action": ""]))[0], openList()).contains("Qué hacer"), false)
}

// --- Avisos ---

func testNotify() {
  let open = openList(
    entry(1, ago: 3), entry(2, ago: 2, ["reviewed": true]), entry(3, ago: 1, ["level": "info", "reviewed": false]))
  let mark = open.entries["0000000000000001"]!.mark
  same(mark, "0000000000000001" + String(format: "%016x", 1001))
  same(toNotify(open: open, seen: []).map(\.event.id), ["e1"], "una alerta revisada no avisa")
  same(toNotify(open: open, seen: [mark]), [])
  let changed = openList(entry(1, ["digest": "ffffffffffffffff"]))
  same(toNotify(open: changed, seen: [mark]).map(\.event.id), ["e1"], "con otro contenido avisa de nuevo")
}

/// Lo que macOS no mostró no se da por avisado.
func testBlockedNotices() {
  let alert = entry(1), warning = entry(2, ["level": "aviso"])
  var announcer = Announcer(saved: [])
  var news = announcer.news(openList(alert, warning), state: .alert, newVersion: "2.0.0", canNotify: false)
  same([news.notices.count, news.alerts.count], [0, 1], "la ventana de la alerta sale igual")
  same(announcer.saved, [])
  news = announcer.news(openList(alert, warning), state: .alert, newVersion: "2.0.0", canNotify: false)
  same(news.hasAlert, false, "una sola vez")
  news = announcer.news(openList(alert, warning), state: .alert, newVersion: "2.0.0")
  same(news.notices.map(\.title), ["Aviso · Procesos", "Hay una versión nueva (2.0.0)"], "lo que faltaba")
  same(announcer.saved.count, 2)

  // Pareció que se podía, y falló.
  for notice in news.notices { announcer.forget(notice) }
  same(announcer.saved, [])
  same(announcer.news(openList(alert, warning), state: .alert, newVersion: "2.0.0").notices.count, 2)
  // Con varios juntos en un aviso, vuelven todos menos la alerta, que ya salió en su ventana.
  let nine = [alert] + (2...9).map { entry($0, ["level": "aviso"]) }
  let many = parseOpen(.data(json(Dictionary(uniqueKeysWithValues: nine))))
  announcer = Announcer(saved: [])
  let group = announcer.news(many, state: .alert, newVersion: nil).notices
  same(group.map(\.title), ["1 alerta y 8 avisos sin revisar"])
  announcer.forget(group[0])
  news = announcer.news(many, state: .alert, newVersion: nil)
  same(news.notices.map(\.title), ["8 avisos sin revisar"])
  same(news.hasAlert, false)
}

/// status.json dice que hay una alerta, y en open.json no se ve ninguna.
func testHiddenAlert() {
  let path = folder + "/open.json"
  let bad = entry(1, ["ts": "ayer"]), good = entry(2, ["level": "aviso"])
  let logged = parseEvents(log(
    event("vieja", ago: 50, ["key": "b"]), event("cerrada", ago: 9, ["key": "c"]),
    event("nueva", ago: 5, ["key": bad.0]), event("otra", ago: 2, ["key": "d", "level": "aviso"]),
    event("cerrada-2", ago: 1, ["key": "c", "state": "resolved"])))
  func write(_ data: Data) { try! data.write(to: URL(fileURLWithPath: path)) }
  let ways: [(String, () -> Void)] = [
    ("carpeta", { mkdir(path, 0o700) }), ("enlace", { symlink("/dev/null", path) }),
    ("sin permiso", { write(json([good.0: good.1])); chmod(path, 0) }), ("dañado", { write(Data("{\"a\":".utf8)) }),
    ("una mala entre otras", { write(json([good.0: good.1, bad.0: bad.1])) }), ("no está", {}),
  ]
  for (way, damage) in ways {
    damage()
    let open = parseOpen(readContents(path, limit: maxOpen))
    remove(path)
    same(open.damaged, way != "no está", way)
    same(iconState(status("alert"), open: open, now: now), .alert, way)
    let hidden = findHiddenAlert(status("alert"), open, log: logged)
    same(hidden?.event?.id, "nueva", way)

    var announcer = Announcer(saved: [])
    func news(_ hidden: HiddenAlert?) -> News {
      announcer.news(open, state: .alert, newVersion: nil, hidden: hidden)
    }
    let first = news(hidden)
    same(first.notices.map(\.body).contains("Título nueva"), true, way)
    same([first.hasAlert ? 1 : 0, first.alerts.count], [1, 1], way)
    same(news(hidden).hasAlert, false, "una vez")
    _ = news(nil)
    same(news(hidden).hasAlert, true, "otra vez cuando vuelve a pasar")
    same(announcer.saved.contains { $0.contains(bad.0) || $0.contains("nueva") }, false, "no se guarda")

    // Otra alerta mientras la lista sigue así avisa también. Que su detalle deje de leerse, o que vuelva, no.
    let other = HiddenAlert(event: logged.first { $0.id == "vieja" })
    same(news(other).alerts.map(\.id), ["vieja"], way)
    same([HiddenAlert(event: nil), hidden!, other].map { news($0).hasAlert }, [false, false, false], way)
  }
  // Sin nada útil en el registro, un texto fijo.
  let blind = findHiddenAlert(status("alert"), parseOpen(.unreadable), log: [])
  same(blind, HiddenAlert(event: nil))
  var announcer = Announcer(saved: [])
  let news = announcer.news(parseOpen(.unreadable), state: .alert, newVersion: nil, hidden: blind)
  same(news.notices.map(\.body), ["Hay una alerta y no se pudo leer su detalle. Abre el registro."])
  same([news.hasAlert ? 1 : 0, news.alerts.count], [1, 0])

  // Lo que ya se ve en open.json no está escondido, tampoco si está revisado.
  same(findHiddenAlert(status("alert"), openList(entry(1)), log: logged), nil)
  same(findHiddenAlert(status("change"), parseOpen(.unreadable), log: logged), nil)
  same(findHiddenAlert(nil, parseOpen(.unreadable), log: logged), nil)
  same(findHiddenAlert(status("alert"), openList(entry(1, ["reviewed": true])), log: logged)?.event?.id, "vieja")
}

func testAnnouncer() {
  var announcer = Announcer(saved: [])
  let alert = entry(1), warning = entry(2, ago: 1, ["level": "aviso", "section": 12])
  let change = entry(3, ["level": "cambio"])

  // Mientras falta terminar la instalación, solo alertas. Lo demás queda para después.
  var news = announcer.news(openList(alert, warning), state: .setup, newVersion: "2.0.0")
  same(news.notices.map(\.title), ["Alerta · Procesos"])
  same(news.notices.map(\.body), ["Título e1"])
  same(news.notices.map(\.event), ["e1"])
  same(news.hasAlert, true)
  news = announcer.news(openList(alert, warning), state: .change, newVersion: "2.0.0")
  same(news.notices.map(\.title), ["Aviso · Navegadores", "Hay una versión nueva (2.0.0)"])
  same(news.hasAlert, false)
  news = announcer.news(openList(alert, warning), state: .alert, newVersion: "2.0.0")
  same(news.notices.count, 0, "cada cosa se avisa una vez")

  // Después de abrirse otra vez, repite solo lo que sigue en rojo: cualquiera puede escribir lo que guardó la app.
  same(announcer.saved.contains { $0.hasPrefix(alert.0) }, false)
  announcer = Announcer(saved: announcer.saved + [alert.0 + "00000000000003e9"])
  news = announcer.news(openList(alert, warning, change), state: .alert, newVersion: "2.0.0")
  same(news.notices.map(\.title), ["Alerta · Procesos", "Cambio · Procesos"])
  same(news.hasAlert, true)

  // Algo que se fue y vuelve igual avisa otra vez, y no se guarda más de lo que hace falta.
  _ = announcer.news(openList(), state: .ok, newVersion: nil)
  same(announcer.saved, [])
  same(announcer.news(openList(warning), state: .change, newVersion: nil).notices.count, 1)
  // Si la lista no se puede leer, no se olvida nada.
  _ = announcer.news(parseOpen(.unreadable), state: .change, newVersion: nil)
  same(announcer.news(openList(warning), state: .change, newVersion: nil).notices.count, 0)

  // Muchas a la vez son un solo aviso.
  var flood = Announcer(saved: [])
  let entries = (1...40).map { entry($0, ["level": $0 > 30 ? "alerta" : "aviso"]) }
  news = flood.news(parseOpen(.data(json(Dictionary(uniqueKeysWithValues: entries)))), state: .alert, newVersion: nil)
  same(news.notices.map(\.title), ["10 alertas y 30 avisos sin revisar"])
  same(news.notices[0].event, nil)
  same(news.hasAlert, true)

  // Un texto largo o en varias líneas no llena la pantalla.
  let long = openList(entry(1, ["title": "a\n" + String(repeating: "b", count: 3000)]))
  let body = flood.news(long, state: .alert, newVersion: nil).notices[0].body
  same([body.count, body.filter { $0 == "\n" }.count], [200, 0])
}

func testNewVersion() {
  func newer(_ found: Any, _ installed: String?) -> String? {
    parseUpdate(.data(json(["version": found, "summary": "x", "error": NSNull()]))).newer(than: installed)
  }
  same(newer("1.3.0", "1.2.0"), "1.3.0")
  same(newer("1.10.0", "1.9.0"), "1.10.0")
  same([newer("1.2.0", "1.2.0"), newer("1.1.9", "1.2.0"), newer("1.3.0", nil)], [nil, nil, nil])
  same([newer("1.3", "1.2.0"), newer("1.3.0; rm", "1.2.0"), newer("99999.0.0", "1.2.0"), newer(2, "1.2.0")],
    [nil, nil, nil, nil], "solo una versión de verdad")
  same(parseUpdate(.missing), Update())
  same(parseUpdate(.data(Data("{".utf8))), Update())
  let failed = parseUpdate(.data(json(["version": NSNull(), "summary": NSNull(), "error": "no hay red"])))
  same(failed, Update(version: nil, summary: nil, error: "no hay red"))
  same(["2027-01-15T08:00:00+00:00", "2027-01-15T02:00:00-06:00", "2027-01-15T08:00:00", "ayer"].map {
    parseUpdate(.data(json(["checked": $0]))).checked
  }, [now, now, nil, nil])

  // La versión nueva se ve en el registro aunque lo hayan borrado, y una sola vez.
  let update = Update(version: "1.3.0", summary: "Cambia algo", error: nil)
  let alone = addUpdate([], update, installed: "1.2.0", now: now)
  same(alone.map(\.title), ["Hay una versión nueva (1.3.0)"])
  same([alone[0].level, .actualizacion], [.actualizacion, .actualizacion])
  same(alone[0].detail, "Cambia algo")
  let logged = parseEvents(log(event("v", ["level": "actualizacion", "title": "Hay una versión nueva (1.3.0)"])))
  same(ids(addUpdate(logged, update, installed: "1.2.0", now: now)), ["v"])
  same(addUpdate([], update, installed: "1.3.0", now: now), [])
  same(findEvent(updateId("1.3.0"), in: logged)?.id, "v")
  same(findEvent(updateId("1.3.0"), in: alone)?.title, "Hay una versión nueva (1.3.0)")
  same(["v", updateId("1.3"), "x"].map { findEvent($0, in: logged)?.id }, ["v", nil, nil])
  // Nada del registro puede tener el identificador que pone la app.
  for id in ["update-1.3.0", updateId("1.3.0")] {
    let both = addUpdate(parseEvents(log(event(id))), update, installed: "1.2.0", now: now.addingTimeInterval(1))
    same(both.map(\.level), [.actualizacion, .alerta])
    same(both[0].id == both[1].id, false, id)
    same(findEvent(updateId("1.3.0"), in: both)?.level, .actualizacion)
    same(findEvent(both[1].id, in: both)?.level, .alerta)
  }
}

// --- Las secciones ---

/// Los nombres que ve la persona: «Protecciones», con «Listas», y el de la fila de clone-guard.
func testProtectionNames() {
  let sections = Section.allCases.map(\.name), parts = WatchPart.allCases.map(\.name)
  same(sections, ["Estado", "Registro", "Protecciones", "Repositorios", "Recomendaciones", "Ajustes", "Información"])
  same(parts, ["Qué revisa", "Dominios", "Archivos de inicio", "Proyectos", "Listas"])
  same(sections + parts, (sections + parts).filter { !$0.contains("vigila") }, "el nombre viejo no queda")
  let clone = protections(status(), open: OpenList(), check: .idle, list: nil, wait: Wait(), now: now)
    .first { $0.kind == .clonePrompt }?.name
  same(clone, "Pregunta antes de clonar (clone-guard)")
  // La fila que reemplaza a la del permiso: ya no es un requisito, es la opción de vigilar tu navegador.
  let names = protections(status(), open: OpenList(), check: .idle, list: nil, wait: Wait(), now: now).map(\.name)
  same(names.first { $0 == "Vigilar tu navegador" }, "Vigilar tu navegador")
  same(names.contains("Acceso total al disco"), false, "el nombre viejo no queda")
}

func testClicks() {
  same(Section.allCases.map(\.name), ["Estado", "Registro", "Protecciones", "Repositorios", "Recomendaciones", "Ajustes", "Información"])
  same(SettingsPart.allCases.map(\.name), ["General", "Sandbox"])
  same(WatchPart.allCases.map(\.name), ["Qué revisa", "Dominios", "Archivos de inicio", "Proyectos", "Listas"])
  for symbol in Section.allCases.map(\.symbol) {
    same(NSImage(systemSymbolName: symbol, accessibilityDescription: nil) == nil, false, symbol)
  }

  // Cada línea del menú.
  let waiting = openList(entry(1, ["level": "cambio"])).waiting
  let new = updateId("1.3.0")
  same(destination(of: .open(.overview)), Destination(section: .overview))
  same(destination(of: .open(.log)), Destination(section: .log), "el consejo")
  same(destination(of: .showEvent("e1")), Destination(section: .log, event: "e1"))
  same(destination(of: .showUpdate("1.3.0")), Destination(section: .log, event: new))
  same([.check, .checkUpdate, .hideIcon, .review(waiting)].map { destination(of: $0) }, [nil, nil, nil, nil],
    "no abren la ventana")

  // «Desinstalar…» solo lleva a donde está el botón, aunque la persona haya dejado «Ajustes» en la otra parte.
  same(destination(of: .uninstall), Destination(section: .settings, showsUninstall: true))
  let settings = WindowChoice()
  settings.settingsPart = .sandbox
  settings.open(Destination(section: .settings), wasOpen: true)
  same([settings.settingsPart == .sandbox, settings.showsUninstall], [true, false], "abrir «Ajustes» no cambia de parte")
  settings.open(destination(of: .uninstall)!, wasOpen: true)
  same([settings.section == .settings, settings.settingsPart == .general, settings.showsUninstall], [true, true, true])
  // Una notificación, la ventana de una alerta y «Ver».
  same(destination(ofEvent: "e1"), Destination(section: .log, event: "e1"))
  same(destination(ofEvent: nil), Destination(section: .log), "de varios, o de una que no se pudo leer")
  same(destination(ofEvent: recommendationsId), Destination(section: .recommendations), "el recordatorio")
  let copied = parseEvents(log(event(recommendationsId), event("recommendations", ago: 1)))
  same(copied.map { destination(ofEvent: $0.id).section }, [.log, .log], "nada del registro lleva a otra sección")

  /// Dónde queda la ventana, y con qué elegido en «Registro».
  func shown(_ choice: WindowChoice) -> [String] {
    [choice.section.name, choice.log.event ?? "", choice.log.query, "\(choice.log.filter)", "\(choice.log.scroll)"]
  }
  /// Con la persona en esa sección, un evento elegido y una búsqueda.
  func used(_ section: Section) -> WindowChoice {
    let choice = WindowChoice()
    (choice.section, choice.log.event, choice.log.query, choice.log.filter) = (section, "suyo", "zsh", .alerts)
    return choice
  }
  let fresh = ["", "all", "true"], kept = ["suyo", "zsh", "alerts", "false"]
  same(WindowChoice().section, .overview)
  for section in Section.allCases {
    let choice = used(section)
    choice.open(Destination(section: .overview), wasOpen: true)
    same(shown(choice), [section.name] + kept, "abierta, pasa adelante como está")
    choice.open(Destination(section: .overview), wasOpen: false)
    same(shown(choice), ["Estado", ""] + fresh, "siempre se abre en «Estado», sin lo de la vez anterior")
    for wasOpen in [true, false] {
      let choice = used(section)
      choice.open(Destination(section: .log, event: "e1"), wasOpen: wasOpen)
      same(shown(choice), ["Registro", "e1"] + fresh, "un evento se ve siempre, aunque hubiera un filtro")
    }
    // Con la lista de la izquierda o con el teclado: un filtro de antes podría esconder algo nuevo.
    let picked = used(section)
    picked.section = .log
    same(shown(picked), ["Registro"] + (section == .log ? kept : ["suyo", "", "all", "false"]), "desde \(section.name)")
    let other = used(section)
    other.open(Destination(section: .log), wasOpen: true)
    same(shown(other), ["Registro"] + (section == .log ? kept : [""] + fresh), "elige el más importante")
  }
  let choice = used(.settings)
  choice.part = .files
  choice.open(Destination(section: .overview), wasOpen: true)
  same(choice.part, .files)
  choice.open(Destination(section: .watch), wasOpen: false)
  same([choice.section.name, choice.part.name], ["Protecciones", "Archivos de inicio"], "la respuesta sale donde se pidió")
  choice.open(Destination(section: .overview), wasOpen: false)
  same(choice.part, .areas)
}

func testAreas() {
  same(watchedAreas.map { [$0.name, $0.frequency] }, [
    ["Conexiones y programas abiertos", "cada 10 s"], ["Archivos de inicio de la Terminal", "cada 10 s"],
    ["Lo que arranca solo", "cada 5 min"], ["Navegadores", "cada 5 min"], ["Rastros de malware", "cada 5 min"],
    ["Tareas del editor", "cada 5 min"], ["Protecciones de npm, pnpm, bun y yarn", "cada 5 min"],
    ["Red y certificados", "cada 5 min"],
  ])
  // Todas las secciones de la revisión están en alguna fila. La 9, el bloqueo de dominios, está en «Dominios».
  same(watchedAreas.reduce(into: Set()) { $0.formUnion($1.sections) }, Set(1...13).subtracting([9]))
  // Lo mismo que dice el detalle de un evento.
  for area in watchedAreas {
    for section in area.sections {
      let found = parseEvents(log(event("a", ["section": section])))[0]
      same(source(found)!.contains("10 segundos"), area.frequency == "cada 10 s", area.name)
    }
    same(area.detail.hasSuffix("."), true, area.name)
  }
  // Lo que buscan las secciones 8 y 11 fuera de la lista, con las palabras de sus alertas.
  let checks = try! String(contentsOfFile: Place(testRoot: folder).code + "/lib/checks.zsh", encoding: .utf8)
  for (title, words) in [
    ("Está instalado un paquete falso de NVIDIA", "un paquete falso de NVIDIA"),
    ("Hay un node escondido en ~/.local/bin", "un node escondido en ~/.local/bin"),
    ("Hay un programa de JavaScript escondido en ~/Library/Caches", "un programa escondido en ~/Library/Caches"),
  ] {
    inside(checks, title)
    inside(otherTraces, words)
  }
}

func testSettings() {
  let hash = String(repeating: "3fa9c1d0", count: 5), project = "https://github.com/diegofcornejo/mac-code-guard"
  func build(_ version: String?, _ commit: String? = nil) -> Build {
    func contents(_ text: String?) -> Contents { text.map { .data(Data(($0 + "\n").utf8)) } ?? .missing }
    return Build(version: contents(version), commit: contents(commit))
  }
  let builds = [build("1.1.0", hash), build("1.1.0", hash + "-dirty"), build("1.1.0"), build(nil, hash), build(nil)]
  same(builds.map(\.line), [
    "Versión 1.1.0 · 3fa9c1d", "Versión 1.1.0 · 3fa9c1d, con cambios", "Versión 1.1.0",
    "Versión desconocida · 3fa9c1d", "Versión desconocida",
  ])

  // «La más nueva», solo si lo dice una búsqueda reciente que salió bien.
  func text(_ version: String?, ago: Double? = 0, error: String? = nil, installed: String? = "1.1.0") -> String {
    let checked = ago.map { now.addingTimeInterval(-$0) }
    return versionText(build(installed), Update(version: version, error: error, checked: checked), now: now)
  }
  let day = 86400.0
  same([text("1.1.0"), text("1.0.9"), text("1.1.0", ago: 2 * day - 1)],
    Array(repeating: "1.1.0, la más nueva", count: 3))
  same([text("1.1.0", ago: 2 * day), text("1.1.0", ago: -1), text("1.1.0", ago: nil)],
    ["1.1.0", "1.1.0", "1.1.0"], "una búsqueda vieja, del futuro o sin hora no lo demuestra")
  same([text("1.1.0", error: "sin red"), text(nil), text("1.1"), text("nueva")], ["1.1.0", "1.1.0", "1.1.0", "1.1.0"])
  same([text("1.2.0"), text("1.2.0", ago: 9 * day), text("1.2.0", error: "sin red")],
    Array(repeating: "Hay una versión nueva (1.2.0)", count: 3))
  same([text("1.1.0", installed: nil), text("1.1.0", installed: "rara")], ["Desconocida", "rara"])

  same(whatChanged(build("1.1.0"), Update(version: "1.2.0")), Destination(section: .log, event: updateId("1.2.0")))
  same(whatChanged(build("1.1.0"), Update(version: "1.1.0")), nil, "la página del proyecto")

  same(creditsLicense, "Licencia MIT")
  same(creditsLicenseDetail.contains("Diego Cornejo"), true)
  same(creditsProjects.map(\.name).contains("osv-scanner"), true)
  same(creditsProjects.map(\.name).contains("Apple container"), true)
  same(creditsProjects.allSatisfy { $0.page.url.absoluteString.hasPrefix("https://") }, true)

  // Nada de lo que se abre sale de un archivo.
  same(Page.allCases.map(\.url.absoluteString), [
    project, project + "/blob/main/LICENSE", project + "/blob/main/CHANGELOG.md",
    "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles",
    "x-apple.systempreferences:com.apple.Notifications-Settings.extension",
    "https://objective-see.org/products/lulu.html",
    "https://github.com/apple/container", "https://github.com/abiosoft/colima",
    "https://github.com/google/osv-scanner", "https://osv.dev", "https://www.debian.org",
    "https://nodejs.org", "https://www.npmjs.com", "https://pnpm.io", "https://yarnpkg.com",
    "https://bun.sh", "https://www.python.org", "https://git-scm.com",
    "https://github.com/hagezi/dns-blocklists", "https://www.swift.org",
  ])

  func words(_ row: StateRow) -> [String] { [row.name, row.detail, "\(row.state)", row.word] }
  let sentence = "Sin ellas, solo las alertas se muestran, en su propia ventana."
  same([true, false, nil].map { words(notificationsRow(isAllowed: $0)) }, [
    ["Notificaciones", sentence, "good", "Encendidas"], ["Notificaciones", sentence, "missing", "Apagadas"],
    ["Notificaciones", sentence, "unknown", "No se sabe"],
  ])
  // «Ajustes › General» usa la misma fila que «Estado»: apagada no dice que falta ningún permiso.
  func watch(_ fda: Any, _ on: Bool) -> [String] {
    let rows = protections(
      status("ok", ["fda": fda]), open: OpenList(), check: .idle, list: nil, wait: Wait(), now: now, browserWatch: on)
    return words(permissionRow(rows)!)
  }
  for fda in [true, false, NSNull(), "sí"] as [Any] {
    same(watch(fda, false), ["Vigilar tu navegador", watchOff, "good", "Apagada"], "apagada, \(fda)")
  }
  same(watch(true, true), ["Vigilar tu navegador", watchOn, "good", "Activa"])
  for fda in [false, NSNull(), "sí"] as [Any] {
    same(watch(fda, true), ["Vigilar tu navegador", watchNeeds, "missing", "Falta el permiso"], "encendida, \(fda)")
  }
}

/// Ningún estado depende solo del color, y VoiceOver lee la fila entera.
func testStateWords() {
  let states = [Protection.good, .missing, .stopped, .behind, .unknown]
  same(Set(states.map(\.symbol)).count, 5)
  for symbol in states.map(\.symbol) {
    same(NSImage(systemSymbolName: symbol, accessibilityDescription: nil) == nil, false, symbol)
  }
  func rows(_ state: GuardStatus?, browserWatch: Bool = false) -> [ProtectionRow] {
    protections(state, open: OpenList(), check: .idle, list: nil, wait: Wait(), now: now, browserWatch: browserWatch)
  }
  let good = rows(status())
  same(good.map(\.shown.word), ["Activa", "Activo", "Activa", "Apagada", "Bloqueados", "Apagada", "No se sabe"],
       "el ✓ es un dibujo aparte")
  same(good[1].shown.spoken,
    "npm-guard, Activo, Revisa los paquetes y los proyectos antes de instalarlos, en una Terminal con zsh.")
  same(good[5].shown.spoken, "Vigilar tu navegador, Apagada, \(watchOff)")
  same(rows(status("ok", ["fda": true]), browserWatch: true)[5].shown.spoken,
    "Vigilar tu navegador, Activa, \(watchOn)", "el ✓ de la palabra se dibuja aparte")
  same(rows(status("ok", ["fda": false]), browserWatch: true)[5].shown.word, "Falta el permiso")
  same(rows(status(ago: 700)).map(\.shown.word), [
    "Detenida", "No se sabe", "No se sabe", "No se sabe", "No se sabe", "Apagada", "No se sabe",
  ])
  same(rows(nil)[0].shown.spoken, "Vigilancia de la Mac, No se sabe, La vigilancia no está dando datos.")

  // «Ver la lista» siempre. «Abrir Ajustes…» no está en «Estado»: el paso a paso vive en «Recomendaciones».
  same(good.map(\.button), [nil, nil, nil, nil, .showDomains, nil, .showLists])
  for fda in [true, false, NSNull()] as [Any] {
    for on in [false, true] {
      same(rows(status("ok", ["fda": fda]), browserWatch: on).map(\.button), [nil, nil, nil, nil, .showDomains, nil,
        .showLists], "\(fda), \(on)")
    }
  }

  // «Sin revisar»: los tres primeros, y cuántos más hay.
  func more(_ count: Int) -> [String] {
    let open = parseOpen(.data(json(Dictionary(uniqueKeysWithValues: (0..<count).map { entry($0 + 1) }))))
    let found = overview(
      Summary(), status: status(), open: open, advice: nil, check: .idle, list: nil, wait: Wait(), now: now)
    return ["\(found.first.count)", found.more ?? ""]
  }
  same(
    [more(0), more(1), more(3), more(4), more(7)],
    [["0", ""], ["1", ""], ["3", ""], ["3", "y 1 más"], ["3", "y 4 más"]])
}

// --- Recomendaciones ---

/// Los textos aprobados.
func testRecommendationTexts() {
  same([luluAdvice.name, luluAdvice.text], [
    "LuLu, un cortafuegos gratis",
    "Te pregunta cuando un programa quiere conectarse a internet. mac-code-guard solo reconoce los servidores malos que "
      + "ya se conocen, así que se complementan. Es un proyecto aparte, de Objective-See.",
  ])
  same(luluAdvice.steps, [
    "Desmarca «Allow Installed Programs»: con ella, `node` puede salir sin que te pregunte.",
    "Cuando pregunte por `node` o `python`, permite solo esa dirección, no el programa entero.",
    "LuLu no sabe si un servidor es malo: eso lo decides tú.",
  ])
  same([Firewall.unknown, .none, .lulu, .littleSnitch].map(\.note),
    [nil, nil, "Ya lo tienes", "Ya tienes Little Snitch, que hace lo mismo"])
}

// --- Los navegadores ---

/// Un navegador de browsers.json, con lo que se encontró: el número de su `entry`, el código y el perfil.
func browser(
  _ name: String = "Chrome", profiles: Any = 2, extensions: Any = 14, complete: Any = true,
  found: (Int, String, String)...
) -> [String: Any] {
  let findings = found.map { ["key": entry($0.0).0, "code": $0.1, "profile": $0.2] }
  return ["name": name, "profiles": profiles, "extensions": extensions, "complete": complete, "findings": findings]
}

/// browsers.json, de hace un minuto. `changes` reemplaza campos.
func browsersFile(_ browsers: [String: Any]..., changes: [String: Any] = [:]) -> [String: Any] {
  let base: [String: Any] = ["at": Int(now.timeIntervalSince1970) - 60, "browsers": browsers, "uncovered": [String]()]
  return base.merging(changes) { $1 }
}

/// Lo que diría «Recomendaciones»: el nombre, el estado y cada línea.
func said(_ states: [BrowserState]) -> [[String]] { states.map { [$0.name, $0.state.text] + $0.detail } }

func said(_ file: [String: Any]?, _ open: OpenList = openList(), at time: Date = now, canRead: Bool = true) -> [[String]] {
  said(browserStates(file.flatMap { parseBrowsers(.data(json($0))) }, open, now: time, canRead: canRead))
}

/// Lo que sigue abierto de un navegador, como lo escribe browsers.py.
func mode(_ number: Int, _ name: String = "Chrome", _ changes: [String: Any] = [:]) -> (String, [String: Any]) {
  let base: [String: Any] = [
    "code": "developer_mode", "section": 12, "level": "aviso",
    "detail": "\(name) «Default» permite cargar extensiones que no vienen de la tienda.",
  ]
  return entry(number, base.merging(changes) { $1 })
}
func loose(_ number: Int, _ name: String = "Chrome", _ changes: [String: Any] = [:]) -> (String, [String: Any]) {
  mode(number, name, ["code": "unpacked_extension", "section": 6, "level": "alerta"].merging(changes) { $1 })
}
let isReviewed = ["reviewed": true]
let twoProfiles = "2 perfiles, 14 extensiones"

/// Los textos aprobados, con lo que se ve en la maqueta.
func testBrowserStates() {
  let arc = browser("Arc", profiles: 1, extensions: 9, found: (2, "developer_mode", "Default"))
  let brave = browser("Brave", profiles: 1, extensions: 6), safari = ["uncovered": ["Safari"]]
  let clean = browsersFile(arc, brave, browser(), changes: safari)
  let aviso = browsersFile(browser(found: (1, "developer_mode", "Perfil 1")), brave, arc, changes: safari)
  let accepted = mode(2, "Arc", isReviewed)
  let rest = [
    ["Brave", "Cumple", "1 perfil, 6 extensiones"],
    ["Arc", "Aceptado", "1 perfil, 9 extensiones", "El modo desarrollador está encendido, y lo aceptaste."],
    ["Safari", "No se revisa", "Mira sus extensiones en Safari › Settings › Extensions."],
  ]
  same(said(clean, openList(accepted)), [["Chrome", "Cumple", twoProfiles]] + rest)
  let isOn = "El modo desarrollador está encendido en «Perfil 1». Se apaga en `chrome://extensions`, arriba a la derecha."
  same(said(aviso, openList(mode(1), accepted)), [["Chrome", "Revisa 1 cosa", twoProfiles, isOn]] + rest)
  let unknown = ["Chrome", "Brave", "Arc"].map { [$0, "No se pudo revisar"] } + [rest[2]]
  same(said(clean, openList(accepted), canRead: false), unknown)

  let row = browserStates(parseBrowsers(.data(json(aviso))), openList(mode(1), accepted), now: now, canRead: true)
  same(row.map(\.page), ["chrome://extensions", nil, nil, nil], "el botón solo va donde hay algo que hacer")
  same(row[0].spoken, "Chrome, Revisa 1 cosa, 2 perfiles, 14 extensiones, El modo desarrollador está encendido en «Perfil 1». "
    + "Se apaga en chrome://extensions, arriba a la derecha.")

  // Los números.
  for (profiles, extensions, text) in [
    (1, 1, "1 perfil, 1 extensión"), (1, 0, "1 perfil, sin extensiones"), (3, 2, "3 perfiles, 2 extensiones"),
  ] { same(said(browsersFile(browser(profiles: profiles, extensions: extensions))), [["Chrome", "Cumple", text]]) }
  same(said(browsersFile(changes: ["uncovered": ["Safari", "Firefox"]])), [
    ["Firefox", "No se revisa", "Mira sus extensiones en `about:addons`."], rest[2],
  ])
  same(said(browsersFile()), [])
}

/// Lo que dice una fila con más de una cosa, revisada o sin revisar.
func testBrowserThings() {
  func lines(_ findings: [String: Any], _ entries: (String, [String: Any])...) -> [String] {
    let open = parseOpen(.data(json(Dictionary(uniqueKeysWithValues: entries))))
    return Array(said(browsersFile(findings), open)[0].dropFirst())
  }
  let there = "Se apaga en `chrome://extensions`, arriba a la derecha."
  let ifYours = "Si no la pusiste tú, o te la pidieron en una entrevista, una oferta de trabajo o una página web, haz lo que "
    + "dice «Registro». Si no, se quita en `chrome://extensions`."

  // Una revisada y otra sin revisar: solo se cuenta y se explica la que falta.
  let both = browser(found: (1, "developer_mode", "Default"), (2, "unpacked_extension", "Perfil 1"))
  same(lines(both, mode(1, "Chrome", isReviewed), loose(2)), [
    "Revisa 1 cosa", twoProfiles, "Hay una extensión cargada desde una carpeta en «Perfil 1». " + ifYours,
  ])
  same(lines(both, mode(1), loose(2, "Chrome", isReviewed)), [
    "Revisa 1 cosa", twoProfiles, "El modo desarrollador está encendido en «Default». " + there,
  ])
  same(lines(both, mode(1), loose(2)), [
    "Revisa 2 cosas", twoProfiles, "El modo desarrollador está encendido en «Default». " + there,
    "Hay una extensión cargada desde una carpeta en «Perfil 1». " + ifYours,
  ])
  same(lines(both, mode(1, "Chrome", isReviewed), loose(2, "Chrome", isReviewed)), [
    "Aceptado", twoProfiles, "El modo desarrollador está encendido, y lo aceptaste.",
    "Hay una extensión cargada desde una carpeta, y la aceptaste.",
  ])

  // Varias de lo mismo, en una línea.
  let modes = browser(found: (1, "developer_mode", "A"), (2, "developer_mode", "B"), (3, "developer_mode", "C"))
  same(lines(modes, mode(1), mode(2), mode(3))[0], "Revisa 3 cosas")
  same(lines(modes, mode(1), mode(2), mode(3))[2], "El modo desarrollador está encendido en «A», «B» y «C». " + there)
  let four = browser(
    found: (1, "developer_mode", "A"), (2, "developer_mode", "B"), (3, "developer_mode", "C"), (4, "developer_mode", "D"))
  same(lines(four, mode(1), mode(2), mode(3), mode(4))[2],
    "El modo desarrollador está encendido en «A», «B» y 2 más. " + there)
  // Dos que solo se distinguen en lo que no se ve siguen siendo dos.
  let start = String(repeating: "ñ", count: 45), cut = "«" + String(repeating: "ñ", count: 39) + "…»"
  same(lines(browser(found: (1, "developer_mode", start + "1"), (2, "developer_mode", start + "2")), mode(1), mode(2)), [
    "Revisa 2 cosas", twoProfiles, "El modo desarrollador está encendido en \(cut) y \(cut). " + there,
  ])
  let root = browser("Opera", found: (1, "developer_mode", ""))
  same(lines(root, mode(1, "Opera"))[2],
    "El modo desarrollador está encendido. Se apaga en `opera://extensions`, arriba a la derecha.", "Opera tiene uno solo")
  let loosen = browser(found: (1, "unpacked_extension", "A"), (2, "unpacked_extension", "A"))
  same(lines(loosen, loose(1), loose(2)), [
    "Revisa 2 cosas", twoProfiles, "Hay 2 extensiones cargadas desde una carpeta en «A». Si no las pusiste tú, o te las "
      + "pidieron en una entrevista, una oferta de trabajo o una página web, haz lo que dice «Registro». Si no, se quitan en "
      + "`chrome://extensions`.",
  ])
  same(lines(loosen, loose(1, "Chrome", isReviewed), loose(2, "Chrome", isReviewed)).last,
    "Hay 2 extensiones cargadas desde una carpeta, y las aceptaste.")

  // De lo demás no se explica cómo se arregla: eso lo dice «Registro», y ahí no hay botón.
  let other = ["code": "c2_contact", "section": 7] as [String: Any]
  let one = browser(found: (1, "c2_contact", "Default"))
  same(lines(one, loose(1, "Chrome", other)), ["Revisa 1 cosa", twoProfiles, "«Registro» dice qué es y qué hacer."])
  let row = browserStates(
    parseBrowsers(.data(json(browsersFile(one)))), openList(loose(1, "Chrome", other)), now: now, canRead: true)
  same(row.map(\.page), [nil])
  same(lines(browser(), loose(1, "Chrome", other), loose(2, "Chrome", other)).last, "«Registro» dice qué son y qué hacer.")
  same(lines(both, mode(1), loose(2, "Chrome", other)).last, "«Registro» dice qué es lo demás y qué hacer.")
  same(lines(one, loose(1, "Chrome", other.merging(isReviewed) { $1 })),
    ["Aceptado", twoProfiles, "Hay una alerta que ya revisaste. «Registro» dice qué es."])
  let seen = other.merging(isReviewed) { $1 }
  same(lines(browser(), loose(1, "Chrome", seen), loose(2, "Chrome", seen)).last,
    "Hay 2 alertas que ya revisaste. «Registro» dice qué son.")
  // Una alerta que ya no se ve, y que nadie revisó, sigue pendiente. No hay nada que quitar.
  same(lines(browser(), loose(1, "Chrome", ["state": "resolved"])),
    ["Revisa 1 cosa", twoProfiles, "«Registro» dice qué es y qué hacer."])

  // Un aviso que solo pedía mirarlo, ya revisado, no es algo que no cumple.
  same(lines(browser(found: (1, "new_extension", "Default")), mode(1, "Chrome", ["code": "new_extension", "reviewed": true])),
    ["Cumple", twoProfiles])
  same(lines(browser(found: (1, "new_extension", "Default")), mode(1, "Chrome", ["code": "new_extension"]))[0], "Revisa 1 cosa")

  // Edge no tiene ese botón arriba a la derecha.
  same(lines(browser("Edge", found: (1, "developer_mode", "A")), mode(1, "Edge"))[2],
    "El modo desarrollador está encendido en «A». Se apaga en `edge://extensions`.")
}

/// Los dos archivos no dicen lo mismo: vale lo peor.
func testBrowserFilesThatDiffer() {
  let clean = browsersFile(browser(), browser("Brave")), good = ["Brave", "Cumple", twoProfiles]
  func words(_ file: [String: Any]?, _ entries: (String, [String: Any])...) -> [[String]] {
    let open = parseOpen(.data(json(Dictionary(uniqueKeysWithValues: entries))))
    return said(file, open).map { Array($0.prefix(2)) }
  }
  let review = ["Chrome", "Revisa 1 cosa"], doubt = [["Chrome", "No se pudo revisar"], ["Brave", "No se pudo revisar"]]

  // Está abierto y browsers.json no lo dice: se sabe de quién es por su texto.
  let texts = [
    "Chrome «Default» permite cargar extensiones que no vienen de la tienda.", "Chrome tiene la extensión «x» (y): z.",
    "~/x/y.json es para Chrome. Archivo: /x", "/Library/x.plist ExtensionSettings, para Chrome: a, b",
    "Chrome «x es para Brave.» se conectó con x.example.",
  ]
  for text in texts {
    same(words(clean, mode(1, "", ["detail": text])), [review, ["Brave", "Cumple"]], text)
    same(words(clean, loose(1, "", ["detail": text])), [review, ["Brave", "Cumple"]], text)
  }
  same(said(clean, openList(mode(1)))[0].last,
    "El modo desarrollador está encendido. Se apaga en `chrome://extensions`, arriba a la derecha.", "no se sabe el perfil")
  same(words(browsersFile(browser(), browser("Chrome Beta")), mode(1, "Chrome Beta")),
    [["Chrome", "Cumple"], ["Chrome Beta", "Revisa 1 cosa"]], "el nombre más largo")
  // Si dicen que es de dos, es de los dos.
  same(words(browsersFile(browser(found: (1, "developer_mode", "A")), browser("Brave")), mode(1, "Brave")),
    [review, ["Brave", "Revisa 1 cosa"]])
  // Un navegador que no está en browsers.json sale igual, y nadie pierde su marca si falta el archivo.
  let there = "El modo desarrollador está encendido. Se apaga en `chrome://extensions`, arriba a la derecha."
  same(said(browsersFile(browser("Brave")), openList(mode(1))), [["Chrome", "Revisa 1 cosa", there], good],
    "todo se leyó: no se dice que algo no se pudo leer")
  same(said(nil, openList(mode(1))), [[
    "Chrome", "Revisa 1 cosa", "El modo desarrollador está encendido. Se apaga en `chrome://extensions`, arriba a la derecha.",
    "Falta una revisión completa reciente.",
  ]])
  same(words(nil, mode(1, "Chrome", isReviewed)), [])
  same(words(nil), [])

  // Está en browsers.json y no en open.json, o ahí dice otra cosa.
  let found = browsersFile(browser(found: (1, "developer_mode", "A")), browser("Brave"))
  same(words(found), [review, ["Brave", "Cumple"]])
  same(words(found, mode(1, "Chrome", ["level": "info"])), [review, ["Brave", "Cumple"]])

  // Si nombra a varios, es de todos: uno de los nombres lo pudo elegir quien puso el archivo.
  let isOn = "El modo desarrollador está encendido. Se apaga en"
  let chrome = ["Chrome", "Revisa 1 cosa", twoProfiles, isOn + " `chrome://extensions`, arriba a la derecha."]
  let brave = ["Brave", "Revisa 1 cosa", twoProfiles, isOn + " `brave://extensions`, arriba a la derecha."]
  for text in ["~/x es para Chrome. y es para Brave.", "~/x para Brave: para Chrome.",
    String(repeating: "x para nadie. ", count: 50) + "x para Brave.json es para Chrome."] {
    same(said(clean, openList(mode(1, "", ["detail": text]))), [chrome, brave], text)
  }
  same(said(clean, openList(mode(1, "", ["detail": String(repeating: "x para Chrome.", count: 50)]))), [chrome, good])
  // No se sabe de quién es: puede ser de cualquiera.
  let lost = "En «Registro» hay algo de un navegador, y no se sabe de cuál."
  for text in ["Otra cosa.", "", "Chromex «A» permite", "x es para Firefox.", "x para Chromex.", "x para Chrome"] {
    same(said(clean, openList(mode(1, "", ["detail": text]))), doubt.map { $0 + [lost] }, text)
  }
  // Un navegador que no se conoce no es una respuesta: ese nombre solo lo dice browsers.json.
  let invented = browsersFile(browser(), browser("Brave"), browser("Otro", found: (1, "developer_mode", "A")))
  same(said(invented, openList(mode(1, "", ["detail": "Otra cosa."]))), doubt.map { $0 + [lost] })
  // Lo que solo informa no cuenta.
  same(said(clean, openList(mode(2, "Safari", ["level": "info", "code": "uncovered_browser"]))), [
    ["Chrome", "Cumple", twoProfiles], good,
  ])

  // Más de lo que se mira.
  let many = OpenList(entries: Dictionary(uniqueKeysWithValues: parseOpen(.data(json(Dictionary(
    uniqueKeysWithValues: (1...5001).map { mode($0, "Brave", isReviewed) })))).entries.map { ($0.key, $0.value) }))
  same(said(clean, many)[0], ["Chrome", "No se pudo revisar", "No se pudo leer lo que está sin revisar."])
}

/// «Cumple» no sale con nada de ese navegador sin revisar, en ninguna sección. Los textos son los que escribe cada una.
func testBrowserOwners() {
  let good = [["Chrome", "Cumple", twoProfiles], ["Brave", "Cumple", twoProfiles]]
  let other = "«Registro» dice qué es y qué hacer."
  let home = "~/Library/Application Support", policies = "/Library/Managed Preferences"
  func rows(_ section: Int, _ detail: String, _ changes: [String: Any] = [:]) -> [[String]] {
    let item = entry(1, ["code": "x", "section": section, "level": "alerta", "detail": detail].merging(changes) { $1 })
    return said(browsersFile(browser(), browser("Brave")), openList(item))
  }
  func review(_ name: String) -> [[String]] {
    good.map { $0[0] == name ? [name, "Revisa 1 cosa", twoProfiles, other] : $0 }
  }

  // 1 y 2: el programa, con el nombre entero o cortado a 16 letras, como lo dan lsof y ps.
  for name in ["Google Chrome", "Google Chrome Helper", "Google Chrome He", "Google Chrome Helper (Renderer)"] {
    same(rows(1, "\(name) (pid 7) tiene una conexión abierta con x."), review("Chrome"), name)
  }
  same(rows(1, "Brave Browser He (pid 7) tiene una conexión abierta con x."), review("Brave"))
  same(rows(2, "Chrome (pid 7) está abierto con --x y usa tu perfil real."), review("Chrome"))
  same(rows(2, "Chrome (pid ?) tiene opciones para controlar un navegador.", ["level": "aviso"]), review("Chrome"))
  // 5: el archivo, en la carpeta de la persona o en las del sistema.
  for place in ["\(home)/Google/Chrome", "/Library/Google/Chrome", "/Library/Application Support/Google/Chrome"] {
    same(rows(5, "\(place)/NativeMessagingHosts/x para Brave.json: esconde parte de su texto."), review("Chrome"), place)
  }
  same(rows(5, "\(home)/BraveSoftware/Brave-Browser/NativeMessagingHosts/x.json: x."), review("Brave"))
  // Edge usa otro nombre en las del sistema, y sale aunque no esté en browsers.json.
  for place in ["\(home)/Microsoft Edge", "/Library/Microsoft/Edge", "/Library/Application Support/Microsoft/Edge"] {
    same(rows(5, "\(place)/NativeMessagingHosts/x.json: x."), good + [["Edge", "Revisa 1 cosa", other]], place)
  }
  // 12: también las políticas, para todos o para una persona.
  for place in ["~/Library/Preferences", policies, policies + "/ana"] {
    same(rows(12, "\(place)/com.google.Chrome.plist ExtensionSettings: x"), review("Chrome"), place)
  }

  // Un nombre que empieza igual no es ese navegador, y lo que no es de ninguno no pone en duda a nadie.
  for (section, text) in [
    (1, "node (pid 7) tiene una conexión abierta con x."), (2, "pid 7: Chrome x"),
    (2, "Google Chrome for Testing (pid 7) está abierto con --x."), (2, "Google Chrome fo (pid 7) tiene x."),
    (2, "node (pid 7) tiene opciones para controlar un navegador, y no se sabe qué perfil usa."),
    (5, "\(home)/Google/ChromeX/NativeMessagingHosts/x.json: x."),
    (5, "\(home)/Otro/Google/Chrome/x.json para Chrome. x."), (3, "~/Library/LaunchAgents/com.google.Chrome.plist: x."),
  ] { same(rows(section, text), good, text) }
  // El nombre más largo.
  let two = browsersFile(browser(), browser("Chrome Beta"), browser("Chrome Canary"))
  for (text, name) in [
    ("\(home)/Google/Chrome Beta/NativeMessagingHosts/x.json: x.", "Chrome Beta"), ("Chrome Canary (pid 7) x", "Chrome Canary"),
    ("Google Chrome Ca (pid 7) x", "Chrome Canary"), ("Google Chrome Be (pid 7) x", "Chrome Beta"),
  ] {
    let open = openList(entry(1, ["code": "x", "section": 5, "detail": text]))
    same(said(two, open).filter { $0[1] != "Cumple" }.map(\.[0]), [name], text)
  }

  // Lo que no se pudo leer dice el lugar en el título o en el detalle. Solo deja en duda a su navegador, y si no está en la
  // Mac, a ninguno.
  let nothing = "Si ahí hay un problema, no se puede ver.", unread = "Algo no se pudo leer. «Registro» dice qué."
  for section in [5, 6, 7, 12] {
    for (title, detail) in [
      ("No se pudo leer \(home)/Google/Chrome: macOS no lo permite", "No se pudo revisar \(home)/Google/Chrome. " + nothing),
      ("No se pudo revisar \(home)/Google/Chrome: hay demasiado", nothing),
      ("No se pudo revisar \(policies)/ana/com.google.Chrome.plist: la revisión tardó demasiado", nothing),
      ("No se entiende un archivo del navegador", "\(home)/Google/Chrome/x está dañado, y no se pudo revisar. " + nothing),
    ] {
      let changes = ["title": title, "level": "aviso", "code": "blocked"]
      same(rows(section, detail, changes), [["Chrome", "No se pudo revisar", unread], good[1]], title)
      let edge = [title, detail].map {
        $0.replacingOccurrences(of: "Google/Chrome", with: "Microsoft Edge")
          .replacingOccurrences(of: "com.google.Chrome", with: "com.microsoft.Edge")
      }
      same(rows(section, edge[1], changes.merging(["title": edge[0]]) { $1 }), good, edge[0])
    }
  }
  same(rows(2, "No se pudo revisar la lista de procesos. " + nothing, ["code": "blocked", "level": "aviso"]), good)
}

/// El programa auxiliar, que es el que se conecta, puede llamarse igual en varios navegadores. Es de los que están en
/// browsers.json; si no hay ninguno, de todos.
func testSharedNames() {
  let chromes = ["Chrome", "Chrome Beta", "Chrome Canary"], arcs = ["Arc", "Dia"]
  let shared = [
    (names: ["Google Chrome Helper", "Google Chrome He", "Google Chrome Helper (Renderer)"], owners: chromes),
    (names: ["Browser Helper", "Browser Helper (", "Browser Helper (Renderer)"], owners: arcs),
  ]
  let macs = [["Chrome"], ["Chrome", "Chrome Canary"], ["Arc"], ["Arc", "Dia"], [], ["Brave"], chromes + ["Brave"] + arcs]
  func check(_ detail: String, _ owners: [String], section: Int = 1) {
    let open = openList(entry(1, ["code": "c2_connection", "section": section, "level": "alerta", "detail": detail]))
    for mac in macs {
      let here = owners.filter(mac.contains), found = here.isEmpty ? owners : here, what = "\(detail) en \(mac)"
      let saved = parseBrowsers(.data(json(browsersFile(changes: ["browsers": mac.map { browser($0) }]))))
      let states = browserStates(saved, open, now: now, canRead: true)
      same(states.filter { $0.state == .review(1) }.map(\.name), found, what)
      same(states.filter { $0.state == .good }.map(\.name), mac.filter { !found.contains($0) }, what)
      same(mark(of: .recommendations, open, states, pending: 0)?.text, "!", what)
    }
  }
  for (names, owners) in shared {
    for name in names { check("\(name) (pid 7) tiene una conexión abierta con x.", owners) }
  }
  // De ese mismo programa, la sección 2 dice de quién es, si lo sabe. Antes de la 1.2.0 escribía «Browser».
  for (who, owners) in [("Arc o Dia", arcs), ("Arc", ["Arc"]), ("Dia", ["Dia"]), ("Browser", arcs)] {
    check("\(who) (pid 7) tiene opciones para controlar un navegador, y no se sabe qué perfil usa.", owners, section: 2)
  }
  // El nombre de la app es de una sola.
  for (name, owner) in [
    ("Google Chrome", "Chrome"), ("Google Chrome Beta", "Chrome Beta"), ("Google Chrome Ca", "Chrome Canary"),
    ("Google Chrome Canary Helper", "Chrome Canary"), ("Arc", "Arc"), ("Arc Helper", "Arc"), ("Dia Helper (Rend", "Dia"),
  ] { check("\(name) (pid 7) tiene una conexión abierta con x.", [owner]) }
}

/// browsers.json lo puede escribir cualquier programa. Mienta como mienta, lo que está abierto enciende la marca, y ese
/// navegador no dice que cumple.
func testLyingBrowsers() {
  let home = "~/Library/Application Support/Google/Chrome", at = Int(now.timeIntervalSince1970)
  let found = [
    2: "Chrome (pid 7) está abierto con --x y usa tu perfil real.", 5: "\(home)/NativeMessagingHosts/x.json: x.",
    6: "Chrome «Default» tiene la extensión «x» (y): z.", 7: "Chrome «Default» se conectó con x.example.",
    12: "\(home)/External Extensions/x para Brave.json es para Chrome. Archivo: /x.crx",
  ]
  let clean = browser(), whole = browsersFile(clean)
  let lies: [(String, [String: Any]?)] = [
    ("sin el archivo", nil), ("sin navegadores", browsersFile()), ("sin eso", whole),
    ("de otro", browsersFile(clean, browser("Brave", found: (1, "x", "Default")))),
    ("solo de otro", browsersFile(browser("Brave", found: (1, "x", "Default")))),
    ("de uno que no existe", browsersFile(browser("Otro", found: (1, "x", "Default")))),
    ("con otra clave", browsersFile(browser(found: (2, "developer_mode", "Default")))),
    ("con otro código", browsersFile(browser(found: (1, "blocked", "Default")))),
    ("sin perfiles", browsersFile(browser(profiles: 0))), ("de ayer", browsersFile(clean, changes: ["at": at - 86_400])),
    ("de mañana", browsersFile(clean, changes: ["at": at + 86_400])), ("dañado", ["at": "x"]),
  ]
  for (section, detail) in found {
    let open = openList(entry(1, ["code": "x", "section": section, "level": "alerta", "detail": detail]))
    for (lie, file) in lies {
      let saved = file.flatMap { parseBrowsers(.data(json($0))) }, what = "sección \(section), \(lie)"
      let states = browserStates(saved, open, now: now, canRead: true)
      same(states.first?.name, "Chrome", what)
      inside(states.first?.state.text ?? "", "Revisa")
      same(states.map(\.state.text).contains("Cumple"), false, what)
      same(mark(of: .recommendations, open, states, pending: 0)?.text, "!", what)
      same(browsersNote(saved, states, open, now: now, hasReview: true), nil, what)
    }
  }

  // Un nombre que comparten varios: siempre es de alguno, y la marca no se apaga.
  for name in ["Google Chrome Helper", "Browser Helper"] {
    let open = openList(entry(1, ["code": "x", "section": 1, "level": "alerta", "detail": "\(name) (pid 7) tiene x."]))
    for (lie, file) in lies {
      let states = browserStates(file.flatMap { parseBrowsers(.data(json($0))) }, open, now: now, canRead: true)
      same(states.contains { $0.state.text.hasPrefix("Revisa") }, true, "\(name), \(lie)")
      same(mark(of: .recommendations, open, states, pending: 0)?.text, "!", "\(name), \(lie)")
    }
  }

  // Lo mismo si no se sabe de cuál es. Una vez revisado, la marca se apaga y la duda sigue.
  for section in [6, 7, 12] {
    for (lie, file) in lies {
      let saved = file.flatMap { parseBrowsers(.data(json($0))) }, what = "sección \(section), \(lie)"
      for isSeen in [false, true] {
        let open = openList(entry(1, ["code": "x", "section": section, "detail": "Otra cosa.", "reviewed": isSeen]))
        let states = browserStates(saved, open, now: now, canRead: true)
        same(states.contains { $0.state == .good && $0.name == "Chrome" && lie != "de otro" }, false, what)
        if !isSeen { same(mark(of: .recommendations, open, states, pending: 0)?.text, "!", what) }
        if states.isEmpty {
          same(browsersNote(saved, states, open, now: now, hasReview: true),
            "En «Registro» hay algo de un navegador, y no se sabe de cuál.", what)
        }
      }
    }
  }
}

/// «Cumple» es una promesa: con cualquier duda no sale.
func testBrowserDoubts() {
  let clean = browsersFile(browser()), unread = "Algo no se pudo leer. «Registro» dice qué."
  let old = "Falta una revisión completa reciente.", lost = "No se pudo leer lo que está sin revisar."
  let good = [["Chrome", "Cumple", twoProfiles]]
  func unknown(_ line: String) -> [[String]] { [["Chrome", "No se pudo revisar", line]] }

  // La hora: hasta 15 minutos, y nunca futura.
  let at = now.addingTimeInterval(-60)
  same(said(clean, at: at), good)
  same(said(clean, at: at.addingTimeInterval(900)), good)
  same(said(clean, at: at.addingTimeInterval(901)), unknown(old))
  same(said(clean, at: at.addingTimeInterval(-1)), unknown(old))

  // Algo de ese navegador no se leyó. Lo dice cualquiera de los dos archivos, también si está revisado.
  same(said(browsersFile(browser(complete: false))), unknown(unread))
  same(said(browsersFile(browser(profiles: 0))), unknown(unread))
  let two = browser("Brave", profiles: 1, extensions: 0), fine = ["Brave", "Cumple", "1 perfil, sin extensiones"]
  for code in ["blocked", "damaged_browser_file"] {
    same(said(browsersFile(browser(found: (1, code, "Default")))), unknown(unread), code)
    for changes in [[:], isReviewed] as [[String: Any]] {
      let item = mode(1, "", ["code": code, "detail": "~/x está dañado."].merging(changes) { $1 })
      same(said(browsersFile(browser(found: (1, code, "Default")), two), openList(item)),
        unknown(unread) + [fine], "\(code), y se sabe de quién")
      same(said(browsersFile(browser(), two), openList(item)),
        unknown(unread) + [["Brave", "No se pudo revisar", unread]], code)
      let named = openList(mode(1, "Chrome", ["code": code].merging(changes) { $1 }))
      same(said(browsersFile(browser(), two), named), unknown(unread) + [fine], "\(code), y lo dice su texto")
    }
  }
  let failed = mode(1, "", ["code": "check_failed", "level": "info", "section": 6, "detail": "No terminó «check_browsers»."])
  same(said(clean, openList(failed)), unknown(unread))

  // open.json se perdió, está dañado o le falta algo.
  same(said(clean, OpenList(isMissing: true)), unknown(lost))
  same(said(clean, parseOpen(.data(Data("{".utf8)))), unknown(lost))
  same(said(clean, openList(("x", [:]))), unknown(lost))

  // Una duda no tapa lo que hay que revisar, y tapa lo aceptado.
  let isOn = "El modo desarrollador está encendido en «A». Se apaga en `chrome://extensions`, arriba a la derecha."
  let found = browser(complete: false, found: (1, "developer_mode", "A"))
  same(said(browsersFile(found), openList(mode(1))), [["Chrome", "Revisa 1 cosa", isOn, unread]])
  same(said(browsersFile(found), openList(mode(1)), canRead: false), [["Chrome", "Revisa 1 cosa", isOn]])
  same(said(browsersFile(found), openList(mode(1, "Chrome", isReviewed))), unknown(unread))
}

/// browsers.json lo puede escribir cualquier programa.
func testBrowsersFile() {
  func parse(_ value: Any) -> Browsers? { parseBrowsers(.data(json(value))) }
  let found = parse(browsersFile(browser(found: (1, "developer_mode", "Perfil 1")), changes: ["uncovered": ["Safari"]]))
  same(found, Browsers(
    at: now.addingTimeInterval(-60),
    browsers: [.init(name: "Chrome", profiles: 2, extensions: 14, complete: true, findings: [
      .init(key: entry(1).0, code: "developer_mode", profile: "Perfil 1"),
    ])], uncovered: ["Safari"]))

  same(parseBrowsers(.missing), nil)
  same(parseBrowsers(.unreadable), nil)
  for text in ["", "{", "[]", "null", "{}", String(repeating: "[", count: 100_000)] {
    same(parseBrowsers(.data(Data(text.utf8))), nil, String(text.prefix(9)))
  }
  let long = String(repeating: "x", count: 65)
  let bad: [[String: Any]] = [
    browser(long), browser(""), browser(profiles: -1), browser(profiles: 100_001), browser(profiles: "2"),
    browser(profiles: true), browser(profiles: 1.5), browser(extensions: -1), browser(extensions: 100_001),
    browser(complete: 1), browser(complete: "true"), browser(complete: NSNull()), browser(found: (1, "", "A")),
    browser(found: (1, long, "A")), browser(found: (1, "developer_mode", long)),
    ["name": "Chrome", "profiles": 1, "extensions": 1, "complete": true],
    ["name": "Chrome", "profiles": 1, "extensions": 1, "complete": true, "findings": [["code": "x", "profile": "A"]]],
  ]
  for one in bad {
    same(parse(browsersFile(one)), nil, "\(one)")
    same(parse(browsersFile(browser("Brave"), one)), nil, "\(one)")
  }
  for changes in [["at": "ayer"], ["at": NSNull()], ["at": true], ["uncovered": 1], ["uncovered": [1]], ["uncovered": [long]]]
    as [[String: Any]] { same(parse(browsersFile(browser(), changes: changes)), nil, "\(changes)") }
  same(parse(browsersFile(browser(), browser())), nil, "dos veces el mismo: uno de los dos miente")

  // Un nombre que no se conoce no sale, ni en una lista ni en la otra.
  same(said(browsersFile(browser("Chr\u{202e}ome"), browser("Netscape"), browser("Safari"), browser("Brave"),
    changes: ["uncovered": ["Chrome", "Otro", "Safari", "Safari"]])).map(\.[0]), ["Brave", "Safari"])

  // El nombre de un perfil lo elige otro: ni caracteres que engañan, ni la letra de la Terminal, ni una fila enorme.
  func line(_ profile: String) -> String {
    said(browsersFile(browser(found: (1, "developer_mode", profile))), openList(mode(1)))[0][3]
  }
  let end = "». Se apaga en `chrome://extensions`, arriba a la derecha."
  same(line("a\u{202e}b\u{1b}[31m\n`c`  d"), "El modo desarrollador está encendido en «a?b?[31m 'c' d" + end)
  same(line(String(repeating: "ñ", count: 61)),
    "El modo desarrollador está encendido en «" + String(repeating: "ñ", count: 39) + "…" + end)
}

/// Lo que dice la tarjeta si no hay ninguna fila.
func testBrowserNotes() {
  func note(_ file: [String: Any]?, _ open: OpenList = openList(), hasReview: Bool = true) -> String? {
    let saved = file.flatMap { parseBrowsers(.data(json($0))) }
    return browsersNote(saved, browserStates(saved, open, now: now, canRead: true), open, now: now, hasReview: hasReview)
  }
  let notYet = "Todavía no se revisan. Falta la próxima revisión completa."
  let none = "No hay navegadores que revisar en esta Mac."
  let old = "Falta una revisión completa reciente.", failed = "No se pudieron revisar los navegadores. «Registro» dice por qué."
  func unread(_ changes: [String: Any] = [:]) -> OpenList {
    openList(mode(1, "", ["code": "blocked", "detail": "Si ahí hay un problema, no se puede ver."].merging(changes) { $1 }))
  }

  // Sin el archivo: solo falta la primera revisión si no hubo ninguna.
  same(note(nil, hasReview: false), notYet)
  same(note(nil), old)
  same(note(nil, unread()), failed)
  same(note(nil, unread(isReviewed)), failed, "revisado o no, ahí dice por qué")
  same(note(nil, unread(), hasReview: false), failed)
  same(note(nil, unread(["section": 2])), old, "es de otra cosa")
  // Que Safari no se revisa se sabe siempre: no es algo que falte mirar.
  let safari = mode(2, "", ["code": "uncovered_browser", "level": "info", "detail": "mac-code-guard no revisa Safari."])
  same(note(nil, openList(safari)), old)
  same(note(browsersFile(), openList(safari)), none)
  // Con una fila, la tarjeta ya no dice que falta la primera.
  same(note(nil, openList(mode(1)), hasReview: false), nil)

  same(note(browsersFile()), none)
  same(note(browsersFile(), hasReview: false), none)
  for ago in [901, -1] { same(note(browsersFile(changes: ["at": Int(now.timeIntervalSince1970) - ago])), old, "\(ago)") }
  same(note(browsersFile(), unread()), failed)
  same(note(browsersFile(browser())), nil)
  same(note(browsersFile(changes: ["uncovered": ["Safari"]])), nil)
}

/// La marca de «Recomendaciones» en la lista de la ventana.
func testSectionMarks() {
  func marks(_ open: OpenList, _ states: [BrowserState.State], pending: Int = 0) -> [SectionMark?] {
    let browsers = states.map { BrowserState(name: "Chrome", detail: [], state: $0) }
    return Section.allCases.map { mark(of: $0, open, browsers, pending: pending) }
  }
  let pill = SectionMark(text: "!", level: .aviso, spoken: "hay algo por revisar")
  func expected(_ recommendation: SectionMark?, log: SectionMark? = nil) -> [SectionMark?] {
    // Estado, Registro, Vigilar, Repositorios, Recomendaciones, Ajustes e Información.
    [nil, log, nil, nil, recommendation, nil, nil]
  }
  same(marks(openList(), [.good, .review(1)]), expected(pill))
  same(marks(openList(), [.review(9), .review(3)]), expected(pill), "sin número")
  same(marks(openList(), [.good, .accepted, .unknown, .uncovered]), expected(nil))
  same(marks(openList(), []), expected(nil))
  // Las recomendaciones pendientes: el número, en amarillo, también con algo de un navegador sin revisar. Sin ninguna
  // pendiente, queda el «!» de siempre.
  let one = SectionMark(text: "1", level: .aviso, spoken: "1 recomendación pendiente")
  let two = SectionMark(text: "2", level: .aviso, spoken: "2 recomendaciones pendientes")
  same(marks(openList(), [], pending: 1), expected(one))
  same(marks(openList(), [.good, .review(1)], pending: 1), expected(one), "el número manda")
  same(marks(openList(), [.good], pending: 2), expected(two))
  same(marks(openList(), [.review(4), .review(2)], pending: 2), expected(two))
  // Algo sin revisar que no se sabe de qué navegador es, aunque ninguna fila lo diga.
  let lost = mode(1, "", ["detail": "Otra cosa."]), badge = SectionMark(text: "1", level: .aviso, spoken: "1 sin revisar")
  same(marks(openList(lost), [.unknown]), expected(pill, log: badge))
  same(marks(openList(lost), []), expected(pill, log: badge))
  same(marks(openList((lost.0, lost.1.merging(isReviewed) { $1 })), [.unknown]), expected(nil))
  for changes in [["section": 2], ["code": "blocked"]] as [[String: Any]] {
    same(marks(openList((lost.0, lost.1.merging(changes) { $1 })), [.unknown]), expected(nil, log: badge), "\(changes)")
  }
  // «Registro», como siempre: cuántos hay, con el color del más grave.
  same(marks(openList(mode(1), loose(2), mode(3, "Chrome", isReviewed)), []),
    expected(nil, log: SectionMark(text: "2", level: .alerta, spoken: "2 sin revisar")))
}

/// El número amarillo de «Recomendaciones»: LuLu y «Vigilar tu navegador». Solo es un número: no decide el ícono.
func testPendingRecommendations() {
  func pending(_ firewall: Firewall, isOff: Bool = false, browserWatch: Bool, fda: Bool?) -> Int {
    pendingRecommendations(firewall: firewall, isOff: isOff, browserWatch: browserWatch, fda: fda)
  }
  // LuLu solo: falta un cortafuegos que pregunte, y sin saber si hay uno sigue pendiente.
  for firewall in [Firewall.unknown, .none] {
    same(pending(firewall, browserWatch: true, fda: true), 1, "\(firewall)")
  }
  // El navegador solo: ya hay LuLu o Little Snitch, y la opción no está encendida con su permiso.
  for firewall in [Firewall.lulu, .littleSnitch] {
    same(pending(firewall, browserWatch: false, fda: true), 1, "\(firewall)")
    same(pending(firewall, browserWatch: true, fda: false), 1, "encendida sin el permiso")
    same(pending(firewall, browserWatch: true, fda: nil), 1, "sin saber si está el permiso")
    same(pending(firewall, browserWatch: true, fda: true), 0, "las dos resueltas")
  }
  // Las dos.
  same(pending(.unknown, browserWatch: false, fda: nil), 2)
  same(pending(.none, browserWatch: false, fda: true), 2)
  // «No me interesa»: LuLu deja de contar, tenga o no uno; la opción, si está pendiente, sigue contando.
  for firewall in [Firewall.unknown, .none, .lulu, .littleSnitch] {
    same(pending(firewall, isOff: true, browserWatch: true, fda: true), 0, "\(firewall)")
    same(pending(firewall, isOff: true, browserWatch: false, fda: true), 1, "\(firewall)")
  }
}

/// Con la revisión y events.py de verdad, y un navegador inventado: los nombres, las claves y los textos son los mismos.
func testRealBrowsers() {
  let place = Place(testRoot: folder), support = folder + "/home/Library/Application Support"
  let chrome = support + "/Google/Chrome", brave = support + "/BraveSoftware/Brave-Browser"
  func write(_ path: String, _ value: Any) {
    let url = URL(fileURLWithPath: path)
    try! FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
    try! json(value).write(to: url)
  }
  func lib(_ code: String) -> Outcome {
    run([place.python, "-I", "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); " + code, place.code + "/lib"],
      environment: place.environment)
  }
  /// Lo que hace la vigilancia en una revisión completa con todo lo que puede ser de un navegador. `ps` y `lsof` dicen eso, y
  /// `extra` son más órdenes, antes de revisar.
  func review(ps: String = "", lsof: String = "p1\ncx", _ extra: String = "") {
    let code = """
      source "$1/lib/common.zsh"; source "$1/lib/indicators.zsh"; source "$1/lib/checks.zsh"
      ps() { print -r -- "$PS" }
      servers=(${=C2_IPS_FAMILY})
      lsof() { print -r -- "${LSOF/BAD/$servers[1]}" }
      \(extra)
      FINDINGS=() BLOCKED=()
      check_network; check_browser_flags; check_native_hosts; check_browsers
      print -rn -- "${(j::)FINDINGS}" |
        "$PYTHON" -I -B "$LIB/events.py" "$DATA" reconcile --sections 1,2,5,6,7,12 --full --fda 1 --blocked "${(j:,:)BLOCKED}"
      """
    let words = ["/bin/zsh", "-fc", code, "-", place.code]
    let own = [
      "HOME": folder + "/home", "PYTHON": place.python, "SYS": folder + "/root", "PS": ps.isEmpty ? "x" : ps, "LSOF": lsof,
    ]
    let done = run(words, environment: place.environment.merging(own) { $1 })
    same([done.error, "\(done.code)"], ["", "0"])
  }
  let monitor = Monitor(place: place, search: { _ in .none })
  var readings = 0
  monitor.onRead = { _ in readings += 1 }
  /// El nombre y el estado de cada uno, en una lectura que empezó después de este momento: la segunda.
  func shows(_ expected: [[String]], _ step: String, line: UInt = #line) {
    for _ in 1...2 {
      let before = readings
      monitor.refresh()
      same(wait { readings > before }, true, "no se leyó", line: line)
    }
    same(said(monitor.browsers).map { Array($0.prefix(2)) }, expected, step, line: line)
  }
  func reviewAll() {
    for item in parseOpen(readContents(place.data + "/open.json", limit: maxOpen)).waiting {
      let order = Order.review(key: item.key, digest: item.digest, state: item.event.state)
      same(run(place.words(for: order), environment: place.environment).code, 0)
    }
  }

  // La misma tabla, y en el mismo orden.
  let table = lib("import browser_files; print(*('|'.join(b) for b in browser_files.BROWSERS), sep='\\n')").output
  same(table.split(separator: "\n").map(String.init),
    knownBrowsers.map { [$0.name, $0.folder, $0.app, $0.id, $0.systemFolder].joined(separator: "|") })
  let count = lib("import browsers; print(browsers.MAX_COUNT)").output
  same(count.trimmingCharacters(in: .whitespacesAndNewlines), "\(maxCount)")
  let limit = lib("import store; print(store.LIMITS['browsers.json'])").output
  same(limit.trimmingCharacters(in: .whitespacesAndNewlines), "\(maxBrowsers)")

  mkdir(place.data, 0o700)
  monitor.start()
  same(wait { monitor.browsersNote != nil }, true)
  inside(monitor.browsersNote!, "Todavía no se revisan.")
  write(chrome + "/Default/Preferences", [String: Any]())
  write(chrome + "/Profile 1/Preferences", [String: Any]())
  write(brave + "/Default/Preferences", [String: Any]())
  review()
  shows([["Chrome", "Cumple"], ["Brave", "Cumple"]], "sin nada que revisar")
  same(monitor.browsers[0].detail, ["2 perfiles, sin extensiones"])
  same(monitor.browsersNote, nil)

  // Todo lo que se puede encontrar, y cada cosa es de Chrome aunque browsers.json no diga nada.
  let id = String(repeating: "a", count: 32), other = String(repeating: "b", count: 32)
  write(chrome + "/Profile 1/Preferences", ["extensions": [
    "ui": ["developer_mode": true],
    "settings": [
      id: ["location": 4, "path": "/x es para Brave.", "manifest": ["name": "x, para Brave: y"]],
      other: ["location": 2, "manifest": ["name": "y"]],
    ],
  ]])
  write(chrome + "/Profile 1/Network Persistent State", ["net": ["http_server_properties": ["servers": [
    ["server": "https://raro.sbs"], ["server": "https://sitio-raro.com"],
  ]]]])
  write(chrome + "/External Extensions/\(id).json", ["external_crx": "/x.crx"])
  let policy = ["ExtensionInstallForcelist": [id], "ExtensionInstallSources": ["https://x.example/*"]]
  let plist = folder + "/home/Library/Preferences/com.google.Chrome.plist"
  try! FileManager.default.createDirectory(atPath: folder + "/home/Library/Preferences", withIntermediateDirectories: true)
  try! PropertyListSerialization.data(fromPropertyList: policy, format: .xml, options: 0).write(to: URL(fileURLWithPath: plist))
  review()
  shows([["Chrome", "Revisa 8 cosas"], ["Brave", "Cumple"]], "de todo")
  let full = contents(place.data + "/browsers.json")
  write(place.data + "/browsers.json", ["at": Int(Date().timeIntervalSince1970), "uncovered": [String](), "browsers": [
    ["name": "Chrome", "profiles": 2, "extensions": 0, "complete": true, "findings": [Any]()] as [String: Any],
    ["name": "Brave", "profiles": 1, "extensions": 0, "complete": true, "findings": [Any]()],
  ]])
  shows([["Chrome", "Revisa 8 cosas"], ["Brave", "Cumple"]], "un browsers.json que miente no quita nada")
  try! full.write(to: URL(fileURLWithPath: place.data + "/browsers.json"))
  let open = contents(place.data + "/open.json")
  write(place.data + "/open.json", [String: Any]())
  shows([["Chrome", "Revisa 8 cosas"], ["Brave", "Cumple"]], "un open.json vacío, tampoco")
  try! open.write(to: URL(fileURLWithPath: place.data + "/open.json"))

  // La persona lo acepta, y después lo arregla.
  reviewAll()
  shows([["Chrome", "Aceptado"], ["Brave", "Cumple"]], "aceptado")
  remove(plist)
  remove(chrome + "/External Extensions/\(id).json")
  remove(chrome + "/Profile 1/Network Persistent State")
  write(chrome + "/Profile 1/Preferences", [String: Any]())
  review()
  shows([["Chrome", "Cumple"], ["Brave", "Cumple"]], "arreglado")

  // Las otras secciones: una conexión, otro programa que lo controla y un puente. Cada una es de Chrome por su texto.
  let program = "Google Chrome", hosts = chrome + "/NativeMessagingHosts"
  let line = "    7     1 S    Google Chrome    /Applications/\(program).app/\(program) --remote-debugging-port=9"
  let network = "p7\ncGoogle\\x20Chrome\\x20He\nn127.0.0.1:5->BAD:443"
  let alert = [["Chrome", "Revisa 1 cosa"], ["Brave", "Cumple"]], fine = [["Chrome", "Cumple"], ["Brave", "Cumple"]]
  review(lsof: network)
  shows(alert, "conectado")
  reviewAll()
  review()
  shows(fine, "ya no está conectado")
  review(lsof: network.replacingOccurrences(of: "Google\\x20Chrome\\x20He", with: "Browser\\x20Helper"))
  shows(fine + [["Arc", "Revisa 1 cosa"], ["Dia", "Revisa 1 cosa"]], "un auxiliar de Arc o de Dia")
  reviewAll()
  review()
  shows(fine, "ya no está conectado")
  review(ps: line)
  shows(alert, "controlado")
  same(monitor.browsers[0].detail.last, "«Registro» dice qué es y qué hacer.")
  same(mark(of: .recommendations, monitor.open, monitor.browsers, pending: 0)?.text, "!")
  reviewAll()
  review()
  shows(fine, "ya no lo controlan")
  write(hosts + "/x para Brave.json", ["name": "x", "path": "/x/Library/Caches/x"])
  review()
  shows(alert, "con un puente sospechoso")
  remove(hosts + "/x para Brave.json")
  review()
  reviewAll()
  review()
  shows(fine, "sin el puente")
  chmod(hosts, 0)
  review()
  shows([["Chrome", "No se pudo revisar"], ["Brave", "Cumple"]], "con los puentes cerrados")
  chmod(hosts, 0o700)
  chmod(chrome, 0)
  review()
  shows([["Chrome", "No se pudo revisar"], ["Brave", "Cumple"]], "con todo cerrado")
  chmod(chrome, 0o700)

  // Un archivo que nombra a otro navegador es de los dos. Y con un browsers.json que miente, también.
  write(chrome + "/External Extensions/x para Brave.json", ["external_crx": "/x.crx"])
  review()
  let both = [["Chrome", "Revisa 1 cosa"], ["Brave", "Revisa 1 cosa"]]
  shows(both, "nombra a dos")
  write(place.data + "/browsers.json", ["at": Int(Date().timeIntervalSince1970), "browsers": [Any](), "uncovered": [String]()])
  shows(both, "un browsers.json vacío no quita nada")
  remove(chrome + "/External Extensions/x para Brave.json")
  review()
  reviewAll()
  review()
  shows(fine, "sin ese archivo")

  // Uno que no está en la Mac: lo suyo no pone en duda a los demás, y si hay algo que revisar, sale.
  let edge = folder + "/root/Library/Managed Preferences/com.microsoft.Edge.plist"
  write(edge, [String]())  // crea la carpeta
  try! Data("nada".utf8).write(to: URL(fileURLWithPath: edge))
  review()
  shows(fine, "una política dañada de otro")
  try! PropertyListSerialization.data(fromPropertyList: policy, format: .xml, options: 0).write(to: URL(fileURLWithPath: edge))
  review()
  shows(fine + [["Edge", "Revisa 2 cosas"]], "una política de otro")
  same(monitor.browsers.last?.detail, ["«Registro» dice qué son y qué hacer."], "todo se leyó")
  remove(edge)
  review()
  reviewAll()
  review()
  shows(fine, "sin la política")

  // La revisión se corta después de una buena.
  review("cp -R $LIB $DATA/lib; LIB=$DATA/lib; print 'raise SystemExit(1)' > $LIB/browsers.py")
  shows([], "cortada")
  same(monitor.browsersNote, "No se pudieron revisar los navegadores. «Registro» dice por qué.")
  review()
  shows(fine, "otra vez entera")

  // Un archivo dañado deja en duda a su navegador, y a ningún otro.
  try! Data("{".utf8).write(to: URL(fileURLWithPath: brave + "/Default/Preferences"))
  review()
  shows([["Chrome", "Cumple"], ["Brave", "No se pudo revisar"]], "dañado")
  reviewAll()
  shows([["Chrome", "Cumple"], ["Brave", "No se pudo revisar"]], "marcarlo como revisado no hace que se haya leído")
  write(brave + "/Default/Preferences", [String: Any]())
  review()
  shows([["Chrome", "Cumple"], ["Brave", "Cumple"]], "otra vez bien")

  // Sin el permiso, aunque todo lo demás diga que sí.
  var state = try! JSONSerialization.jsonObject(with: contents(place.data + "/status.json")) as! [String: Any]
  state["fda"] = false
  write(place.data + "/status.json", state)
  shows([["Chrome", "No se pudo revisar"], ["Brave", "No se pudo revisar"]], "sin permiso")
  review()
  shows([["Chrome", "Cumple"], ["Brave", "Cumple"]], "con el permiso")
  remove(place.data + "/status.json")
  shows([["Chrome", "No se pudo revisar"], ["Brave", "No se pudo revisar"]], "sin el estado")

  // Con una carpeta en lugar del archivo no se sabe nada, y «Estado» lo dice.
  review()
  shows([["Chrome", "Cumple"], ["Brave", "Cumple"]], "con el estado")
  remove(place.data + "/browsers.json")
  mkdir(place.data + "/browsers.json", 0o700)
  shows([], "sin el archivo")
  same(monitor.browsersNote, "Falta una revisión completa reciente.")
  same(monitor.advice?.title, "No se puede leer «browsers.json»")
}

func contents(_ path: String) -> Data { FileManager.default.contents(atPath: path)! }

/// La lectura puede esperar unos segundos a que events.py termine: la hora es la de después, no la de antes.
func testBrowsersReadLate() {
  let place = Place(testRoot: folder)
  func write(_ name: String, _ value: Any) {
    try! json(value).write(to: URL(fileURLWithPath: place.data + "/" + name))
  }
  func state(_ state: String) {
    let time = iso(Date())
    write("status.json", ["state": state, "ts": time, "full_ts": time, "fda": true, "incomplete": false, "unchecked": [Int]()])
  }
  mkdir(place.data, 0o700)
  write("open.json", [String: Any]())
  state("alert")  // open.json no tiene esa alerta: la lectura espera a que cambie este archivo
  let monitor = Monitor(place: place, search: { _ in .none })
  var first: [[String]]?
  monitor.onRead = { _ in first = first ?? said(monitor.browsers) }
  monitor.start()
  same(wait(1.5) { first != nil }, false)
  write("browsers.json", [
    "at": Int(Date().timeIntervalSince1970), "browsers": [browser()], "uncovered": [String](),
  ] as [String: Any])
  state("ok")
  same(wait { first != nil }, true)
  same(first, [["Chrome", "Cumple", twoProfiles]])
}

func testFirewall() {
  same(Place(testRoot: "").applications, ["/Applications", Place(testRoot: "").home + "/Applications"])
  let place = Place(testRoot: folder), files = FileManager.default
  let folders = [folder + "/root/Applications", folder + "/home/Applications"]
  same(place.applications, folders)
  same(findFirewall(in: place), .none, "sin esas carpetas")

  func install(_ path: String) { try! files.createDirectory(atPath: path, withIntermediateDirectories: true) }
  func remove(_ path: String) { try! files.removeItem(atPath: path) }
  for folder in folders {
    for name in ["LuLu", "LuLu.app.zip", "Lu.app", "Little Snitch Mini.app"] { install(folder + "/" + name) }
  }
  same(findFirewall(in: place), .none, "otros nombres")
  for folder in folders {
    for (name, firewall) in [("LuLu.app", Firewall.lulu), ("Little Snitch.app", .littleSnitch)] {
      install("\(folder)/\(name)")
      same(findFirewall(in: place), firewall, "\(folder)/\(name)")
      remove("\(folder)/\(name)")
    }
  }
  // Con los dos, el texto de Little Snitch quita los consejos de LuLu.
  for (one, other) in [(0, 1), (1, 0), (0, 0), (1, 1)] {
    let paths = [folders[one] + "/LuLu.app", folders[other] + "/Little Snitch.app"]
    paths.forEach(install)
    same(findFirewall(in: place), .littleSnitch, "los dos")
    paths.forEach(remove)
  }

  // La ventana y el recordatorio lo saben en un minuto, o al abrir «Recomendaciones».
  var time = now
  let monitor = Monitor(place: place, clock: { time })
  same(monitor.firewall, .unknown)
  monitor.start()
  wait { monitor.firewall != .unknown }
  same(monitor.firewall, .none)
  install(folders[0] + "/LuLu.app")
  time += 60
  monitor.refresh()
  wait { monitor.firewall != .none }
  same(monitor.firewall, .lulu)
  remove(folders[0] + "/LuLu.app")
  monitor.lookForFirewall()
  wait { monitor.firewall != .lulu }
  same(monitor.firewall, .none, "sin esperar el minuto")
}

/// Una carpeta en un disco de red puede no contestar nunca. Es solo una recomendación: ninguna alerta la espera.
func testFirewallThatDoesNotAnswer() {
  let place = Place(testRoot: folder), turn = NSLock(), answer = DispatchSemaphore(value: 0)
  mkdir(place.data, 0o700)
  var searches = 0, time = Date(), reads = 0
  func count() -> Int { turn.withLock { searches } }
  /// Encuentra uno y otro, para que se note cuándo terminó cada búsqueda.
  let monitor = Monitor(place: place, clock: { time }) { _ in
    let number = turn.withLock {
      searches += 1
      return searches
    }
    answer.wait()
    return number % 2 == 1 ? .lulu : .littleSnitch
  }
  monitor.onRead = { _ in reads += 1 }
  monitor.start()
  same(wait { reads > 0 && count() == 1 }, true, "se lee sin esperarla")

  let alert = entry(1, ["ts": iso(time)])
  try! json([alert.0: alert.1]).write(to: URL(fileURLWithPath: place.data + "/open.json"))
  for _ in 1...5 {
    time += 60
    monitor.refresh()
    monitor.lookForFirewall()
  }
  same(wait { monitor.summary.state == .alert }, true, "la alerta llega igual")
  same(monitor.firewall, .unknown)

  // Contesta. Las que se pidieron mientras tanto no se juntaron: sale una sola, porque ya pasó más de un minuto.
  for _ in 1...100 { answer.signal() }
  same(wait { monitor.firewall == .lulu }, true)
  monitor.refresh()
  same(wait { monitor.firewall == .littleSnitch }, true)
  same([wait(1) { count() > 2 }, count() > 2], [false, false], "se juntaron")

  /// Si busca otra vez cuando pasan esos segundos.
  func looks(after seconds: Double) -> Bool {
    let before = monitor.firewall
    time += seconds
    monitor.refresh()
    return wait(2) { monitor.firewall != before }
  }
  same([0, 59, 1, 59, 1].map(looks), [false, false, true, false, true], "una por minuto")
  same(looks(after: -3600), true, "el reloj volvió atrás")
}

let day = 86400.0
func at(_ days: Double) -> Date { now.addingTimeInterval(days * day) }

extension Reminder {
  /// Si avisa en ese momento. Lo que no se dice no lo impide.
  mutating func isShown(
    _ time: Date, _ state: IconState = .ok, open: OpenList = OpenList(), others: [Notice] = [],
    firewall: Firewall = .none, canNotify: Bool = true, line: UInt = #line
  ) -> Bool {
    let found = notice(state, open: open, others: others, firewall: firewall, canNotify: canNotify, now: time)
    if let found {
      same(found, Notice(
        title: "Una recomendación: LuLu",
        body: "Te pregunta antes de que un programa se conecte a internet. Mira por qué, o di que no te interesa.",
        event: recommendationsId), line: line)
      same(next, time.addingTimeInterval(30 * day), "el siguiente", line: line)
    }
    return found != nil
  }
}

func testReminder() {
  // El primero, un día después de que termine la instalación. Los siguientes, cada 30. La app se abre antes de la primera
  // revisión, puede haber una alerta, y el último paso puede quedar para otro día.
  var reminder = Reminder(next: nil, isOff: false)
  let before: [(Double, IconState)] = [
    (-3, .stale), (-2.9, .alert), (-2.8, .setup), (-2, .stale), (-1, .setup), (-0.1, .setup), (-0.01, .change),
  ]
  for (days, state) in before {
    same(reminder.isShown(at(days), state), false, "\(state)")
    same(reminder, Reminder(next: nil, isOff: false), "\(state): no demuestra que la instalación terminó")
  }
  same(reminder.isShown(now), false)
  same(reminder, Reminder(next: at(1), isOff: false), "mañana")
  same([reminder.isShown(at(0.5)), reminder.isShown(at(1).addingTimeInterval(-1))], [false, false])
  same(reminder.next, at(1), "no se aplaza cada vez que se mira")
  same(reminder.isShown(at(1)), true)
  same([at(1), at(1).addingTimeInterval(3), at(31).addingTimeInterval(-1)].map { reminder.isShown($0) },
    [false, false, false], "una sola vez")
  same(reminder.isShown(at(31)), true)

  // Si toca y no se puede, espera, y sale en cuanto se puede.
  let reviewed = openList(entry(1, ["reviewed": true])), waiting = openList(entry(1, ["level": "aviso"]))
  let limits: [(String, (inout Reminder) -> Bool)] = [
    ("falta instalar", { $0.isShown(at(2), .setup) }), ("amarillo", { $0.isShown(at(2), .change) }),
    ("rojo", { $0.isShown(at(2), .alert) }), ("detenida", { $0.isShown(at(2), .stale) }),
    ("algo sin revisar", { $0.isShown(at(2), open: waiting) }),
    ("sin notificaciones", { $0.isShown(at(2), canNotify: false) }),
    ("no se sabe si hay uno", { $0.isShown(at(2), firewall: .unknown) }),
  ]
  for (what, isShown) in limits {
    var reminder = Reminder(next: at(1), isOff: false)
    same([isShown(&reminder), isShown(&reminder)], [false, false], what)
    same(reminder, Reminder(next: at(1), isOff: false), what)
    same(reminder.isShown(at(2).addingTimeInterval(3), open: reviewed), true, "después de: \(what)")
  }

  // Con otro aviso en la misma lectura, vuelve al día siguiente y no 3 segundos después.
  let update = Notice(title: "Hay una versión nueva (1.3.0)", body: "x", event: updateId("1.3.0"))
  for state in [IconState.ok, .change] {
    reminder = Reminder(next: at(1), isOff: false)
    same(reminder.isShown(at(2), state, others: [update]), false)
    same([at(2).addingTimeInterval(3), at(3).addingTimeInterval(-1), at(3)].map { reminder.isShown($0) },
      [false, false, true], "después de otro aviso, en \(state)")
  }
  reminder = Reminder(next: at(5), isOff: false)
  same(reminder.isShown(at(2), others: [update]), false)
  same(reminder.next, at(5), "si todavía no toca, otro aviso no lo mueve")
  // Al abrir la app salen los avisos, y todavía no se sabe si hay un cortafuegos.
  reminder = Reminder(next: at(1), isOff: false)
  same(reminder.isShown(at(2), others: [update], firewall: .unknown), false)
  same([at(2).addingTimeInterval(3), at(3)].map { reminder.isShown($0) }, [false, true])

  // La casilla. Al desmarcarla, el siguiente es 30 días después.
  reminder = Reminder(next: at(1), isOff: false)
  reminder.turn(off: true, now: now)
  same(reminder.isOff, true)
  same([1, 2, 40, 400].map { reminder.isShown(at($0)) }, [false, false, false, false], "marcada, nunca")
  reminder.turn(off: false, now: at(400))
  same(reminder, Reminder(next: at(430), isOff: false))
  same([reminder.isShown(at(430).addingTimeInterval(-1)), reminder.isShown(at(430))], [false, true])

  // macOS no lo mostró: vuelve al día siguiente.
  reminder.failed(now: at(430))
  same(reminder, Reminder(next: at(431), isOff: false))
  same([reminder.isShown(at(431).addingTimeInterval(-1)), reminder.isShown(at(431))], [false, true])

  // Con la app cerrada dos meses, uno y no dos.
  reminder = Reminder(next: at(1), isOff: false)
  same([at(61), at(61).addingTimeInterval(3), at(62)].map { reminder.isShown($0) }, [true, false, false])
}

/// Borrar LuLu, o una actualización que lo quita un momento, no hace salir el recordatorio.
func testReminderAfterFirewall() {
  for firewall in [Firewall.lulu, .littleSnitch] {
    for (state, next) in [(IconState.ok, nil), (.ok, at(-5)), (.change, at(1)), (.alert, at(1)), (.stale, at(1))] {
      let what = "\(firewall), \(state)"
      var reminder = Reminder(next: next, isOff: false), saves = 0
      for hour in 0...(60 * 24) {
        let old = reminder
        same(reminder.isShown(at(Double(hour) / 24), state, firewall: firewall), false, what)
        if reminder != old { saves += 1 }
      }
      same((1...61).contains(saves), true, "\(what): se guarda una vez al día como máximo, y fueron \(saves)")
      same([at(60).addingTimeInterval(3), at(88.9)].map { reminder.isShown($0) }, [false, false], "\(what): ya no está")
      same(reminder.isShown(at(90)), true, "\(what): unos 30 días después")
    }
  }
}

/// Lo que se guarda lo puede cambiar cualquier programa, y el reloj puede estar mal.
func testWrongReminderDates() {
  var reminder = Reminder(next: at(30).addingTimeInterval(1), isOff: false)
  same(reminder.isShown(now), false)
  same(reminder.next, at(30), "a más de 30 días, se corrige")
  same(reminder.isShown(at(2)), false)
  same(reminder.next, at(30), "una sola vez: no se aleja cada día")
  same(reminder.isShown(at(30)), true)

  // Avisó con el reloj adelantado, que después vuelve a su hora.
  reminder = Reminder(next: at(90), isOff: false)
  same(reminder.isShown(at(100)), true)
  same([reminder.isShown(now), reminder.isShown(at(1))], [false, false], "no se repite")
  same(reminder.next, at(30), "ni se calla para siempre")

  same(Reminder(saved: nil, isOff: false), Reminder(next: nil, isOff: false), "falta: mañana")
  same(Reminder(saved: at(3), isOff: true), Reminder(next: at(3), isOff: true))
  let damaged: [Any] = [
    "mañana", 3, true, [at(1)], Data(), Date.distantFuture, Date(timeIntervalSinceReferenceDate: .nan),
    Date(timeIntervalSinceReferenceDate: .infinity),
  ]
  for value in damaged {
    var reminder = Reminder(saved: value, isOff: false)
    same(reminder.isShown(now), false, "\(value)")
    same(reminder.next, at(30), "\(value)")
  }
}

// --- Menú ---

func testMenu() {
  func lines(_ open: OpenList, _ update: Update = Update(), _ state: GuardStatus? = status("change")) -> [MenuLine] {
    menuLines(summarize(state, open: open, version: "1.2.0", wait: Wait(), now: now), open: open, update: update)
  }
  same(lines(openList(), Update(), status()), [
    .text("Todo limpio"), .text("Última revisión completa: hace un momento"), .separator,
    .item("Abrir mac-code-guard…", .open(.overview)), .item("Revisar ahora", .check),
    .item("Buscar actualizaciones ahora", .checkUpdate), .separator,
    .item("Ocultar ícono", .hideIcon), .item("Desinstalar…", .uninstall),
  ])

  same(lines(openList(), Update(), status("ok", ["unchecked": [7]]))[0], .text(unseen))
  same(Array(lines(openList(), Update(), status("ok", ["full_ts": iso(8 * 3600)])).prefix(2)),
    [.text(notRecent), .text("Última revisión completa: hace 8 h")])

  // «Ya revisé» vale por lo que el menú muestra, con el contenido que tenía al abrirlo.
  let one = openList(entry(1, ["level": "cambio", "title": "Cambió ~/.zshrc"]), entry(2, ["level": "aviso"]))
  let change = one.entries["0000000000000001"]!
  same(Array(lines(one)[3...5]),
    [.item("Cambió ~/.zshrc", .showEvent("e1")), .item("Ya revisé el cambio", .review([change])), .separator])
  let many = (1...7).map { entry($0, ago: Double($0), ["level": "cambio", "title": "C\($0)"]) }
  let list = parseOpen(.data(json(Dictionary(uniqueKeysWithValues: many))))
  same(Array(lines(list)[3...9]),
    (1...5).map { .item("C\($0)", .showEvent("e\($0)")) } + [
      .text("y 2 más en el registro"), .item("Ya revisé estos 5 cambios", .review(Array(list.waiting.prefix(5)))),
    ])

  // El que dice que quizá falta un cambio se revisa en el registro, no desde el menú.
  let lost = openList(entry(1, ["level": "cambio", "section": 0, "code": "pending_lost", "title": "Quizá falta"]))
  same(Array(lines(lost)[3...4]), [.item("Quizá falta", .showEvent("e1")), .separator])
  let seen = lines(openList(entry(1, ["level": "cambio", "reviewed": true])))
  same(seen.contains { if case .item(_, .review) = $0 { true } else { false } }, false)

  // «Revisar ahora» se nota también con la ventana cerrada.
  func title(_ line: MenuLine) -> String {
    switch line { case .text(let text), .item(let text, _): return text; case .separator: return "-" }
  }
  func menu(_ check: CheckState = .idle, _ advice: Advice? = nil, canNotify: Bool = true) -> [MenuLine] {
    let summary = summarize(status(), open: OpenList(), version: "1.2.0", wait: Wait(), now: now)
    return menuLines(summary, open: OpenList(), update: Update(), check: check, advice: advice, canNotify: canNotify)
  }
  same(menu(.asked(now)).filter { title($0).hasPrefix("Revis") }, [.text("Revisando…")])
  let silent = Advice(title: "La vigilancia no respondió", reason: "x", action: "x")
  same(menu(.unanswered(now), silent)[2], .item("La vigilancia no respondió…", .open(.log)))
  same(menu(.unanswered(now), silent).contains(.item("Revisar ahora", .check)), true)
  same(Array(lines(openList(), Update(), status("setup")).prefix(4)), [
    .text("Falta terminar la instalación"), .text("Última revisión completa: hace un momento"),
    .item("Ver qué falta…", .open(.overview)), .separator,
  ])
  let known = Advice(title: "Todo limpio", reason: "x", action: "x")
  same(menu(.idle, known).count, menu().count, "lo que ya dice arriba no se repite")
  let off = MenuLine.text("macOS no está mostrando los avisos. Mira Ajustes › Notificaciones")
  same([menu(canNotify: false)[2], menu()[2]], [off, .separator])

  let update = Update(version: "1.3.0", summary: "x", error: nil)
  same(lines(openList(), update)[3], .item("Hay una versión nueva (1.3.0)…", .showUpdate("1.3.0")))
  same(lines(openList(), Update(version: nil, summary: nil, error: "sin red\nni nada"))[3],
    .text("No se pudieron buscar actualizaciones: sin red ni nada"))
  let long = lines(openList(entry(1, ["level": "cambio", "title": String(repeating: "x", count: 4000)])))[3]
  same(long, .item(String(repeating: "x", count: 69) + "…", .showEvent("e1")))
}

// --- Archivos ---

func testReading() {
  func path(_ name: String) -> String { folder + "/" + name }
  func write(_ name: String, _ text: String) { try! Data(text.utf8).write(to: URL(fileURLWithPath: path(name))) }
  write("bien", "hola")
  same(readContents(path("bien"), limit: 4), .data(Data("hola".utf8)))
  same(readContents(path("bien"), limit: 3), .unreadable, "pasa del límite")
  same(readContents(path("falta"), limit: 9), .missing)
  same(readContents(path("falta/x"), limit: 9), .missing)
  symlink(path("bien"), path("enlace"))
  same(readContents(path("enlace"), limit: 9), .unreadable)
  mkfifo(path("tuberia"), 0o600)
  same(readContents(path("tuberia"), limit: 9), .unreadable, "no se queda esperando")
  same(readContents(folder, limit: 9), .unreadable)
  write("cerrado", "x")
  chmod(path("cerrado"), 0)
  same(readContents(path("cerrado"), limit: 9), .unreadable)

  // Del registro se lee el final, desde donde empieza una línea.
  write("registro", "uno\ndos\ntres\n")
  same(readTail(path("registro"), limit: 100), .data(Data("uno\ndos\ntres\n".utf8)))
  same(readTail(path("registro"), limit: 7), .data(Data("tres\n".utf8)))
  same(readTail(path("registro"), limit: 2), .data(Data()))
  same(readTail(path("enlace"), limit: 9), .unreadable)
  same([maxLog, maxOpen, maxSmall], [5 << 20, 8 << 20, 64 << 10])

  var reads = 0
  let file = WatchedFile(path("bien")) { contents -> String in
    reads += 1
    return contents.data.map { String(decoding: $0, as: UTF8.self) } ?? "nada"
  } read: { readContents($0, limit: 99) }
  same([file.value(), file.value()], ["hola", "hola"])
  same(reads, 1, "si no cambió, no se lee otra vez")
  write("bien", "adiós")
  same([file.value(), file.value()], ["adiós", "adiós"])
  same(reads, 2)
  unlink(path("bien"))
  same(file.value(), "nada")
}

// --- Lo que corre la app ---

func testPlace() {
  let real = Place(testRoot: "")
  let home = String(cString: getpwuid(getuid()).pointee.pw_dir)
  same(testRoot, "", "la app instalada no lleva carpeta de prueba")
  setenv("HOME", "/otro", 1)
  setenv("MACGUARD_TEST_ROOT", "/otro", 1)
  same(Place(testRoot: testRoot), real, "nada sale del entorno")
  same(real.code, "/Library/Application Support/MacCodeGuard")
  same(real.data, home + "/Library/Application Support/MacCodeGuard")
  same(real.environment, ["PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": home, "LANG": "es_ES.UTF-8"])

  let groups = run(["/usr/bin/id", "-Gn"], environment: [:]).output.split(whereSeparator: \.isWhitespace)
  same(isAdministrator(), groups.contains("admin"), "lo mismo que ve update.command")

  let place = Place(testRoot: "/T")
  same([place.code, place.data, place.home], [
    "/T/root/Library/Application Support/MacCodeGuard", "/T/home/Library/Application Support/MacCodeGuard",
    "/T/home",
  ])
  same(place.environment["MACGUARD_TEST_ROOT"], "/T")

  // El Python que revisó la instalación, mientras se pueda correr. Se mira cada vez: una actualización se lo puede llevar.
  let apple = "/Library/Developer/CommandLineTools/usr/bin/python3"
  let installed = Place(testRoot: folder), saved = installed.code + "/etc/python"
  same(installed.python, apple)
  chdir("/")  // una ruta que no está completa depende de la carpeta donde se corre
  for (text, wanted) in [
    ("/usr/bin/true\n", "/usr/bin/true"), ("/no/existe\n", apple), ("/usr/bin\n", apple), (saved + "\n", apple),
    ("usr/bin/true\n", apple), ("", apple),
  ] {
    try! Data(text.utf8).write(to: URL(fileURLWithPath: saved))
    same(installed.python, wanted, text)
    same(installed.words(for: .clear)[0], wanted, text)
  }

  // Todo por su ruta completa.
  let change = ListChange(action: .add, kind: .file, value: "a")
  let orders: [Order] = [
    .check, .checkUpdate, .list, .forgetShowIcon, .clear, .export("/x"), .validate(change), .finishInstall,
    .review(key: "k", digest: "d", state: .open), .updateWait(was: 7), .projects, .forget("/x"),
  ]
  for order in orders {
    let words = real.words(for: order)
    same(words[0].hasPrefix("/bin/zsh") || words[0].hasPrefix("/Library/Developer/CommandLineTools/"), true, words[0])
    same(words.contains { $0.hasPrefix(real.code + "/") }, true)
  }
  same(real.words(for: .updateWait(was: 30)), [
    "/bin/zsh", "-f", "/Library/Application Support/MacCodeGuard/mac-code-guard.zsh", "--update-wait", "30",
  ])
  same(real.words(for: .finishInstall), [
    "/bin/zsh", "-f", "/Library/Application Support/MacCodeGuard/mac-code-guard.zsh", "--finish-install",
  ])
  same(real.words(for: .checkUpdate), [
    "/bin/zsh", "-f", "/Library/Application Support/MacCodeGuard/check-update.zsh", "--force",
  ])
  let npmGuard = [real.python, "-I", "-B", "/Library/Application Support/MacCodeGuard/npm-guard/npm-guard.py", "npm"]
  same(real.words(for: .projects), npmGuard + ["--projects", "--json"])
  same(real.words(for: .forget("-x y")), npmGuard + ["--forget", "-x y"])
}

/// De qué commit salió lo instalado. La app lo entiende cuando `mac-code-guard --version` también, y lo dice igual.
func testBuild() {
  let place = Place(testRoot: folder), file = place.code + "/COMMIT"
  let hash = "3fa9c1d" + String(repeating: "0a", count: 16) + "b"
  let page = "https://github.com/diegofcornejo/mac-code-guard/commit/" + hash
  let version = place.build.version!
  same(version.wholeMatch(of: #/[0-9]+\.[0-9]+\.[0-9]+/#) != nil, true, version)
  func shown() -> String {
    let words = ["/bin/zsh", "-f", place.code + "/mac-code-guard.zsh", "--version"]
    return run(words, environment: place.environment).output
  }
  /// Lo que se entiende de un archivo con eso, después de comprobar que `--version` entiende lo mismo.
  func build(_ data: Data) -> Build {
    try! data.write(to: URL(fileURLWithPath: file))
    let found = place.build
    same(shown(), version + (found.short.map { " (\($0))" } ?? "") + "\n", String(decoding: data, as: UTF8.self))
    same(found, Build(version: .data(Data((version + "\n").utf8)), commit: .data(data)))
    return found
  }
  func all(_ build: Build) -> [String?] {
    [build.version, build.commit, "\(build.isChanged)", build.short, build.link?.absoluteString]
  }
  let nothing = [version, nil, "false", nil, nil]
  same(all(place.build), nothing, "sin el archivo")
  same(all(build(Data((hash + "\n").utf8))), [version, hash, "false", "3fa9c1d", page])
  same(all(build(Data((hash + "-dirty\n").utf8))), [version, hash, "true", "3fa9c1d, con cambios", nil],
    "ese commit no es lo que está instalado")

  let short = String(hash.dropLast())
  let bad = [
    "", "\n", hash, hash + "-dirty", hash + "\n\n", hash + "\r\n", hash + " \n", " " + hash + "\n", short + "\n",
    hash + "0\n", hash.uppercased() + "\n", hash + "-DIRTY\n", hash + "-dirty-dirty\n", hash + "-cambios\n",
    "-dirty\n", hash + "\n" + hash + "\n", "\n" + hash + "\n", hash + "\n-dirty\n", short + "g\n", short + "\u{ff10}\n",
    hash + "\u{301}\n", hash + "\0\n", "\u{feff}" + hash + "\n", hash + String(repeating: "\n", count: 90),
    short + "/../../otro\n",
  ].map { Data($0.utf8) } + [Data(short.utf8) + Data([0xff, 0x0a])]
  for data in bad { same(all(build(data)), nothing, String(decoding: data, as: UTF8.self)) }

  // El que no se puede leer, y lo que no es un archivo.
  try! Data((hash + "\n").utf8).write(to: URL(fileURLWithPath: file))
  chmod(file, 0)
  same(all(place.build), nothing)
  remove(file)
  mkdir(file, 0o700)
  same(all(place.build), nothing)
  rmdir(file)
  same(all(Build(version: .missing, commit: .unreadable)), [nil, nil, "false", nil, nil])
  same(all(Build(version: .unreadable, commit: .data(Data((hash + "\n").utf8)))), [nil, hash, "false", "3fa9c1d", page])
}

func testRun() {
  func sh(_ code: String, limit: Double = 20) -> Outcome {
    run(["/bin/sh", "-c", code], environment: ["A": "b"], limit: limit)
  }
  setenv("SECRETO", "x", 1)
  same(sh("echo hola; echo mal >&2; exit 3"), Outcome(code: 3, output: "hola\n", error: "mal\n"))
  let names = sh("/usr/bin/env | /usr/bin/cut -d = -f 1").output.split(separator: "\n").sorted()
  same(names.filter { !["PWD", "SHLVL", "_", "__CF_USER_TEXT_ENCODING"].contains($0) }, ["A"])
  same(sh("pwd; cat; ls /dev/fd | wc -l").output.split(separator: "\n").first, "/", "sin entrada")
  same(run(["/no/existe"], environment: [:]).code, notStarted)
  let start = Date()
  let slow = sh("echo $$; exec /bin/sleep 15", limit: 0.3)
  same(slow.code, tookTooLong)
  let pid = Int32(slow.output.trimmingCharacters(in: .newlines))!
  while kill(pid, 0) == 0 && Date().timeIntervalSince(start) < 5 { usleep(50_000) }
  same(Date().timeIntervalSince(start) < 5, true, "no espera más, y no lo deja corriendo")
  // Los argumentos llegan byte por byte: Process cambia «ñ» por «n» y un signo, y sería otro archivo.
  for text in ["ñ", "n\u{303}", "가", "'\u{301}", "\u{212a}", "a\nb", ""] {
    let found = run(["/usr/bin/printf", "[%s]", text], environment: ["X": text])
    same(Data(found.output.utf8), Data("[\(text)]".utf8), text)
  }
  same(sh("kill -9 $$").code, 137)
  same(sh("kill -TERM $$; echo sigue").output, "", "no hereda señales bloqueadas")
  // Un programa que llena las dos salidas a la vez no se queda esperando.
  let noisy = sh("yes a | head -c 300000; yes b | head -c 300000 >&2")
  same([noisy.output.count, noisy.error.count], [300_000, 300_000])
  // Uno detenido dentro del sistema no termina ni con SIGKILL. Aquí no se le manda ninguna señal, que es lo mismo.
  let stuck = Date()
  same(run(["/bin/sleep", "8"], environment: [:], limit: 0.3, ending: 0).code, tookTooLong)
  same(Date().timeIntervalSince(stuck) < 6, true, "no espera a que termine")
  // Si quien abrió la app ignora SIGCHLD, macOS no dice cómo terminó el programa.
  signal(SIGCHLD, SIG_IGN)
  let unknown = sh("echo hola; exit 3")
  signal(SIGCHLD, SIG_DFL)
  same(unknown, Outcome(code: unknownEnd, output: "hola\n", error: ""))
}

/// Lo que hereda el shell que corre own-list.zsh.
func testEnvironment() {
  for name in ["SECRETO", "BASH_FUNC_x%%", "PATH", "HOME", "MACGUARD_TEST_ROOT", "XPC_PRUEBA"] {
    setenv(name, "() { :; }", 1)
  }
  let place = Place(testRoot: "")
  cleanEnvironment(place)
  let answer = runScript("do shell script \"/usr/bin/env\" without altering line endings").text ?? ""
  let found = answer.split(separator: "\n").map(String.init)
    .filter { !["PWD=", "SHLVL=", "_=", "__CF"].contains(where: $0.hasPrefix) }
  same(found.sorted(), (place.environment.map { "\($0)=\($1)" } + ["XPC_PRUEBA=() { :; }"]).sorted())
}

/// Una revisión que encontró eso, con el events.py de CARPETA.
func findings(_ texts: String..., options: [String]) {
  let place = Place(testRoot: folder), data = Data(texts.joined(separator: "\0").utf8) + Data(texts.isEmpty ? [] : [0])
  try! data.write(to: URL(fileURLWithPath: folder + "/findings"))
  let script = "exec \"$@\" < \"$0\""
  let words = [place.python, "-I", "-B", place.code + "/lib/events.py", place.data, "reconcile"] + options
  same(run(["/bin/sh", "-c", script, folder + "/findings"] + words, environment: place.environment).code, 0)
}
let fullCheck = ["--sections", "1,2,3,4,5,6,7,8,9,10,11,12,13", "--full"]

/// Con mac-code-guard «instalado» en CARPETA: la app entiende lo que escribe events.py, y lo que ella pide funciona.
func testOrders() {
  let place = Place(testRoot: folder)
  func order(_ order: Order) -> Outcome { run(place.words(for: order), environment: place.environment) }
  func contents(_ name: String) -> Contents { readContents(place.data + "/" + name, limit: maxOpen) }
  findings("alerta", "2", "x", "s", "Chrome", "detalle", "míralo ahora",
    "cambio", "4", "y", "s", "Cambió ~/.zshrc", "+ línea", "míralo", options: fullCheck)
  var open = parseOpen(contents("open.json"))
  var state = parseStatus(contents("status.json"))
  same(open.damaged, false)
  same(open.waiting.map(\.event.title), ["Chrome", "Cambió ~/.zshrc"])
  same(open.waiting[0].event.action, "míralo ahora")
  same([state?.state, iconState(state, open: open, now: Date())], [.alert, .alert])
  same(state?.incomplete, false)
  same(state?.unchecked, [])
  let logged = parseEvents(contents("events.jsonl").data ?? Data())
  same(Set(ids(logged)), Set(open.waiting.map(\.event.id)))
  same(mergeEvents(logged, open).count, 2)

  // Revisar: con otro contenido no se marca nada.
  let alert = open.waiting[0]
  same(order(.review(key: alert.key, digest: "0000000000000000", state: alert.event.state)).code, 1)
  same(order(.review(key: alert.key, digest: alert.digest, state: .resolved)).code, 1, "es otra vez la misma, pero volvió")
  same(parseOpen(contents("open.json")), open)
  same(order(.review(key: alert.key, digest: alert.digest, state: alert.event.state)), Outcome(code: 0, output: "", error: ""))
  open = parseOpen(contents("open.json"))
  same(open.entries[alert.key]?.reviewed, true)
  same(open.waiting.map(\.event.title), ["Cambió ~/.zshrc"])

  // Exportar y borrar. El nombre puede ser cualquiera.
  let target = folder + "/-re'gis \"tro\" ñ$(touch x).jsonl"
  same(order(.export(target)).code, 0)
  same(readContents(target, limit: maxLog), contents("events.jsonl"))
  same(order(.clear).code, 0)
  same(parseEvents(contents("events.jsonl").data!)[0].title.hasPrefix("Registro borrado el "), true)
  same(mergeEvents(parseEvents(contents("events.jsonl").data!), parseOpen(contents("open.json"))).count, 3)

  // Los pedidos.
  same(order(.check).code, 0)
  same(contents("request-check"), .data(Data()))
  try! Data().write(to: URL(fileURLWithPath: place.data + "/request-show-icon"))
  same(order(.forgetShowIcon).code, 0)
  same(contents("request-show-icon"), .missing)
  try! Data().write(to: URL(fileURLWithPath: place.data + "/request-show-window"))
  same(order(.forgetShowWindow).code, 0)
  same(contents("request-show-window"), .missing)

  // Una versión nueva: se entiende lo que guarda updates.py, y su evento se encuentra en el registro.
  mkdir(folder + "/main", 0o700)
  try! Data("9999.0.0\n".utf8).write(to: URL(fileURLWithPath: folder + "/main/VERSION"))
  let search = [place.python, "-I", "-B", place.code + "/lib/updates.py", place.data, "found", folder + "/main"]
  same(run(search, environment: place.environment).code, 0)
  let update = parseUpdate(contents("update.json"))
  same([update.version, update.error], ["9999.0.0", nil])
  same(update.summary?.hasPrefix("Este aviso nunca te pide pegar un comando ni escribir una contraseña."), true)
  same(update.summary?.hasSuffix("\n\nEsta versión no trae explicación."), true)
  same(update.newer(than: place.build.version), "9999.0.0")
  let events = parseEvents(contents("events.jsonl").data!)
  same(addUpdate(events, update, installed: place.build.version, now: Date()), events)

  // Con código 3 se muestra el motivo, que nombra el archivo.
  rename(place.data + "/reviewed.json", folder + "/guardado")
  symlink(folder + "/guardado", place.data + "/reviewed.json")
  let change = open.waiting[0]
  let refused = order(.review(key: change.key, digest: change.digest, state: change.event.state))
  same(refused.code, 3)
  inside(problem(.review(key: change.key, digest: change.digest, state: change.event.state), refused)!, "reviewed.json")
  unlink(place.data + "/reviewed.json")

  // Las revisiones limpias.
  findings(options: fullCheck)
  let last = parseEvents(contents("events.jsonl").data!)
  same(last.contains { $0.state == .resolved && $0.level == .alerta }, true)
  state = parseStatus(contents("status.json"))
  same(state?.fullTs != nil, true)

  // Lo que dice «Estado» con lo que guarda events.py, también después de marcarlo como revisado.
  func rows(browserWatch: Bool = false) -> [ProtectionRow] {
    let (state, open) = (parseStatus(contents("status.json")), parseOpen(contents("open.json")))
    return protections(
      state, open: open, check: .idle, list: nil, wait: Wait(), now: Date(), browserWatch: browserWatch)
  }
  func label(_ kind: ProtectionRow.Kind, browserWatch: Bool = false) -> String {
    rows(browserWatch: browserWatch).first { $0.kind == kind }!.label
  }
  same(rows().map(\.state), [.good, .good, .good, .good, .good, .good, .unknown],
    "apagada, nadie dijo si está el permiso")
  let missing = ["aviso", "10", "npm_guard_missing", "s", "La Terminal ya no revisa", "detalle", "míralo"]
  findings(missing.joined(separator: "\0"), options: fullCheck + ["--blocked", "9", "--fda", "0"])
  same(rows().map(\.label), ["✓ Activa", "Falta", "✓ Activa", "Apagada", "No se sabe", "Apagada", "No se sabe"])
  same([label(.browserWatch), label(.browserWatch, browserWatch: true)], ["Apagada", "Falta el permiso"],
    "con el permiso que guarda events.py")
  let gone = parseOpen(contents("open.json")).waiting.first { $0.code == "npm_guard_missing" }!
  same(order(.review(key: gone.key, digest: gone.digest, state: gone.event.state)).code, 0)
  same(parseOpen(contents("open.json")).entries[gone.key]?.reviewed, true)
  same([label(.npmGuard), label(.domains)], ["Falta", "No se sabe"])
  findings(options: ["--sections", "1,2,4"])
  same([label(.npmGuard), label(.domains)], ["Falta", "No se sabe"], "una rápida no las mira")
  findings(options: fullCheck)
  same([label(.npmGuard), label(.domains)], ["✓ Activo", "✓ Bloqueados"])

  // Si se borra la lista, se pierde lo que faltaba. No se sabe hasta la próxima completa, aunque una rápida la rehaga.
  findings(missing.joined(separator: "\0"), options: fullCheck)
  same(order(.review(key: gone.key, digest: gone.digest, state: gone.event.state)).code, 0)
  same([label(.npmGuard), label(.domains)], ["Falta", "✓ Bloqueados"])
  try! FileManager.default.removeItem(atPath: place.data + "/open.json")
  same([label(.npmGuard), label(.domains)], ["No se sabe", "No se sabe"])
  findings(options: ["--sections", "1,2,4"])
  same([label(.npmGuard), label(.domains)], ["No se sabe", "No se sabe"])
  findings(options: fullCheck)
  same([label(.npmGuard), label(.domains)], ["✓ Activo", "✓ Bloqueados"])
}

/// Cada historia, con los títulos que escribe events.py. Casi todo pasa en el mismo segundo.
func testRealStories() {
  let place = Place(testRoot: folder), finding = ["aviso", "13", "new_cert", "s", "Certificado nuevo", "detalle", "míralo"]
  func change(_ words: String...) {
    let program = [place.python, "-I", "-B", place.code + "/lib/events.py", place.data]
    same(run(program + words, environment: place.environment), Outcome(code: 0, output: "", error: ""))
  }
  func shown() -> [[String]] {
    func contents(_ name: String) -> Contents { readContents(place.data + "/" + name, limit: maxOpen) }
    let events = mergeEvents(parseEvents(contents("events.jsonl").data!), parseOpen(contents("open.json")))
    return groupEvents(events).filter { $0.event.level != .limpio }.map { storyLines($0, now: Date()).map(\.what) }
  }
  let look = { findings(finding.joined(separator: "\0"), options: fullCheck) }
  look()
  let key = parseOpen(readContents(place.data + "/open.json", limit: maxOpen)).waiting[0].key
  change("review", key)
  same(shown(), [["Apareció", "Lo marcaste como revisado"]])
  findings(options: fullCheck)
  let first = ["Apareció", "Lo marcaste como revisado", "Ya no está"]
  same(shown(), [first])

  look()
  change("accept", key)
  change("baseline-saved")
  findings(options: fullCheck)
  let rows = shown()
  same(rows.map { $0.filter { !$0.contains(" salir") && !$0.contains(" salió") } },
    [["Apareció", "Lo aceptaste al instalar", "Ya no se avisa: lo aceptaste"], first])
  same(rows.map(\.count), [4, 4], "cada una nombra a la otra")
}

/// Una alerta de principio a fin, con lo que escribe events.py. El registro se escribe antes que open.json: la app puede leer
/// entre los dos, o la lista puede quedarse atrás porque no se pudo escribir.
func testRealListBehind() {
  let place = Place(testRoot: folder)
  func contents(_ name: String) -> Contents { readContents(place.data + "/" + name, limit: maxOpen) }
  /// La única fila de esa alerta: lo que dice, si falta revisarla y qué marcaría el botón.
  func look(_ open: OpenList) -> [String?] {
    let events = mergeEvents(parseEvents(contents("events.jsonl").data!), open)
    let found = groupEvents(events).filter { $0.event.level == .alerta }
    same(found.count, 1)
    let event = open.visible(found[0]), item = open.entry(for: found[0])
    return [event.detail, open.isWaiting(found[0]) ? "falta" : "ya", item?.reviewed == false ? item?.event.detail : nil]
  }
  /// Antes y después de escribir la lista.
  func step(_ change: () -> Void, _ before: [String?], _ after: [String?], line: UInt = #line) {
    let old = parseOpen(contents("open.json"))
    change()
    same(look(old), before, "con la lista de antes", line: line)
    same(look(parseOpen(contents("open.json"))), after, "con la lista al día", line: line)
  }
  func see(_ detail: String) { findings("alerta", "2", "x", "s", "Chrome", detail, "míralo", options: fullCheck) }
  func review() {
    let item = parseOpen(contents("open.json")).waiting[0]
    let order = Order.review(key: item.key, digest: item.digest, state: item.event.state)
    same(run(place.words(for: order), environment: place.environment).code, 0)
  }
  see("uno")
  same(look(parseOpen(contents("open.json"))), ["uno", "falta", "uno"])
  step(review, ["uno", "falta", "uno"], ["uno", "ya", nil])
  step({ see("dos") }, ["dos", "falta", nil], ["dos", "falta", "dos"])
  let last = "tres\n\nAntes: Chrome\ndos"
  step({ see("tres") }, ["tres", "falta", nil], [last, "falta", last])
  step({ findings(options: fullCheck) }, ["tres", "falta", nil], [last, "falta", last])

  // Sin la lista se sabe que falta por el título que escribe events.py.
  for lost in [parseOpen(.missing), parseOpen(.unreadable)] {
    let row = groupEvents(parseEvents(contents("events.jsonl").data!)).first { $0.event.level == .alerta }!
    same([lost.isWaiting(row), lost.visible(row).action == "míralo"], [true, true])
    let alone = groupEvents([row.end!])[0]
    same(lost.visible(alone).title, "Ya no se ve, y nadie la revisó: Chrome")
    same(openList().visible(alone).title, "Ya no se ve: Chrome")
  }
}

/// Marcar como revisado que algo no se pudo mirar no hace que se haya mirado. La app y events.py dicen lo mismo.
func testUnseenParts() {
  let place = Place(testRoot: folder)
  mkdir(place.data, 0o700)
  try! Data().write(to: URL(fileURLWithPath: place.data + "/baseline.txt"))
  func contents(_ name: String) -> Contents { readContents(place.data + "/" + name, limit: maxOpen) }
  /// El ícono, el título y la fila de la vigilancia. El título es también el que guardó events.py.
  func shown(_ step: String) -> [String] {
    let file = contents("status.json"), status = parseStatus(file), open = parseOpen(contents("open.json"))
    let summary = summarize(status, open: open, version: nil, wait: Wait(), now: Date())
    let saved = try! JSONSerialization.jsonObject(with: file.data!) as! [String: Any]
    same(saved["message"] as? String, summary.message, step)
    let row = protections(status, open: open, check: .idle, list: nil, wait: Wait(), now: Date())[0]
    return [summary.state.rawValue, summary.message, row.label, row.detail]
  }
  func names(_ text: String) -> String { "Está activa, pero no se pudo revisar: \(text). Mira el registro." }

  findings(options: fullCheck)
  let clean = shown("limpia")
  same(Array(clean.prefix(3)), ["ok", "Todo limpio", "✓ Activa"])
  let trials: [(section: String, blocked: String, options: [String], text: String)] = [
    ("1", "1", ["--sections", "1,2,4"], "conexiones"), ("7", "7", fullCheck, "navegadores"),
    ("12", "6,7,12", fullCheck + ["--fda", "0"], "navegadores"),
  ]
  for (section, blocked, options, text) in trials {
    func look() {
      findings("aviso", section, "blocked", "s", "No se pudo leer", "detalle", "míralo",
        options: options + ["--blocked", blocked])
    }
    look()
    same(shown(text), ["change", "1 aviso sin revisar", "No se sabe", names(text)])
    let item = parseOpen(contents("open.json")).waiting[0]
    let order = Order.review(key: item.key, digest: item.digest, state: item.event.state)
    same(run(place.words(for: order), environment: place.environment).code, 0)
    same(shown(text), ["ok", unseen, "No se sabe", names(text)], "recién marcado")
    look()
    same(shown(text), ["ok", unseen, "No se sabe", names(text)], "la siguiente tampoco pudo")
    findings(options: fullCheck)
    same(shown(text), clean, "ya se pudo")
  }

  // Lo que dejó la versión 1.0.0, hasta la primera revisión completa.
  var old = try! JSONSerialization.jsonObject(with: contents("status.json").data!) as! [String: Any]
  old["unchecked"] = nil
  try! json(old).write(to: URL(fileURLWithPath: place.data + "/status.json"))
  let open = parseOpen(contents("open.json"))
  same(summarize(parseStatus(contents("status.json")), open: open, version: nil, wait: Wait(), now: Date()).message, unseen)
  same(run(place.words(for: .clear), environment: place.environment).code, 0)
  same(shown("1.0.0"), ["ok", unseen, "No se sabe", watchNotReviewed])
  findings(options: fullCheck)
  same(shown("la primera completa"), clean)
}

func testProblems() {
  func text(_ order: Order, _ code: Int32, _ error: String = "", _ output: String = "") -> String? {
    problem(order, Outcome(code: code, output: output, error: error))
  }
  let review = Order.review(key: "k", digest: "d", state: .open)
  same(text(review, 0), nil)
  inside(text(review, 1, "events.py: no hay")!, "cambió o ya no está")
  inside(text(review, 3, "events.py: open.json: es un enlace\u{202e}\n")!, "«open.json: es un enlace?»")
  inside(text(.check, 3, "No se pudo hacer: mira el registro.\n")!, "No se pudo hacer: mira el registro.")
  // Lo que dice --finish-install es para la Terminal.
  let terminal = "Míralos con «mac-code-guard --pending» y vuelve a correr esto.\n"
  same(text(.finishInstall, 0, "", terminal), nil)
  for (code, said) in [(3, "Hay una alerta que sigue abierta"), (4, "Apareció un aviso"), (5, "no se pudo revisar o guardar")] {
    let shown = text(.finishInstall, Int32(code), "", terminal)!
    inside(shown, said)
    inside(shown, "«Registro»")
    same(shown.contains("--pending") || shown.contains("correr"), false, shown)
  }
  inside(text(.finishInstall, tookTooLong)!, "No respondió a tiempo")
  inside(text(.clear, notStarted)!, "Vuelve a instalar mac-code-guard")
  inside(text(.export("/x"), tookTooLong)!, "No respondió a tiempo")
  inside(text(.clear, unknownEnd)!, "No se sabe si se hizo")
  let denied = "events.py: [Errno 13] Permission denied: '/lugar/x.jsonl'"
  same(text(.export("/lugar/x.jsonl"), 3, denied), "No se puede guardar ahí. Prueba en otra carpeta.")
  inside(text(.export("/lugar/x.jsonl"), 3, "events.py: events.jsonl: es un enlace")!, "«events.jsonl: es un enlace»")
  let change = ListChange(action: .add, kind: .domain, value: "x")
  same(text(.validate(change), 1, "", "«x» no es un dominio.\n"), "«x» no es un dominio.")

  // Lo que le toca a la persona, línea por línea. Las rutas y los motivos los pudo escribir cualquiera.
  let wait = Order.updateWait(was: 7), changed = "~/.npmrc: npm ahora espera 3 días."
  same(text(wait, 0, "", changed), nil)
  same(text(wait, 1, "", "\(changed)\n\n  ~/b\u{202e}.toml: \t no\r se entiende.\n"), changed + "\n~/b?.toml: no? se entiende.")
  let long = String(repeating: "x", count: 5000)
  same(text(wait, 1, "", "\(long)\n\(changed)"), long.prefix(599) + "…\n" + changed)
  same(text(wait, 1, "", String(repeating: "x\n", count: 5000))!.count < 100, true, "taparía la pantalla")
  let most = (1...8).map { "línea \($0)" }.joined(separator: "\n")  // lo más que dice: test_wait_days.zsh las cuenta
  same(text(wait, 1, "", most), most)
  same(text(wait, 1), "Vuelve a instalar mac-code-guard.")
  same(text(wait, 5, "Falta una parte de mac-code-guard.\n"), "Falta una parte de mac-code-guard.")
  let again = " Abre una Terminal y escribe «mac-code-guard --update-wait 7»."
  same(text(wait, tookTooLong), "No respondió a tiempo." + again)
  same(text(wait, unknownEnd), "No se sabe si se hizo." + again)

  // Con la lista dañada, npm-guard.py contesta. Si falla, lo que dice Python no es para la persona.
  same(text(.projects, 1, "", "{}"), "npm-guard va a preguntar en todos tus proyectos.")
  same(text(.projects, 1, "Traceback (most recent call last):"), "Vuelve a instalar mac-code-guard.")
  same(text(.projects, 2, "can't open file"), "Vuelve a instalar mac-code-guard.")
  inside(text(.projects, tookTooLong)!, "No respondió a tiempo")
  same(text(.forget("/x"), 0), nil)
  same(text(.forget("/x"), 1, "npm-guard: «/x» no está"),
    "Ese proyecto ya no está en la lista, o la lista no se pudo cambiar. Mírala otra vez.")
  same(text(.forget("/x"), 2, "can't open file"), "Vuelve a instalar mac-code-guard.")
}

// --- «Protecciones» ---

func testAdminScript() {
  let program = "/bin/zsh -f '/Library/Application Support/MacCodeGuard/own-list.zsh'"
  let privileges = " with administrator privileges"
  let real = adminScript(.ownList, ["add", "domain", "sitio-raro.com"])!
  // Las dos órdenes, enteras. AppleScript quita una de las dos barras.
  same(
    real,
    #"do shell script "/bin/zsh -f '/Library/Application Support/MacCodeGuard/own-list.zsh' $'add' $'domain' "#
      + #"$'sitio-raro.com' 2>&1; printf '\\n%s' $?" with administrator privileges without altering line endings"#)
  same(
    adminScript(.waitDays, ["30"]),
    #"do shell script "/bin/zsh -f '/Library/Application Support/MacCodeGuard/wait-days.zsh' $'30' 2>&1; "#
      + #"printf '\\n%s' $?" with administrator privileges without altering line endings"#)
  let quoted = " $'a\\\\047\\\\314\\\\201\\\\044\\\\040~/b-1_c.zsh' "
  same(adminScript(.ownList, ["a'\u{301}$ ~/b-1_c.zsh"])!.contains(quoted), true)

  /// Lo mismo, sin la contraseña y con un programa que muestra lo que recibe.
  func received(_ arguments: [String]) -> ScriptAnswer {
    let script = adminScript(.ownList, arguments)!
    same(script.utf8.allSatisfy { $0 < 128 }, true, script)
    let harmless = script.replacingOccurrences(of: program, with: "/usr/bin/printf '[%s]\\\\n'")
      .replacingOccurrences(of: privileges, with: "")
    same(harmless.contains("own-list") || harmless.contains("administrator"), false)
    return runScript(harmless)
  }
  func files() -> [String] { try! FileManager.default.contentsOfDirectory(atPath: folder).sorted() }
  FileManager.default.changeCurrentDirectoryPath(folder)
  let before = files()

  // Una comilla con un signo encima no es una comilla para Foundation, y sí para el shell.
  let marks = ["\u{301}", "\u{fe0f}", "\u{20dd}"]
  let marked = ["'", "\"", "\\"].flatMap { sign in marks.map { "a\(sign)\($0)b" } }
  let ascii = (1...127).map { String(UnicodeScalar(UInt8($0))) }
  let attack = "x'\u{301};cd;id -un > corrio;'\u{301}.zsh"
  let hostile = [
    "add", "domain", "a'b", "a\"b", "a\\b", "\\\"; do shell script \"touch x\" \"", "$(touch x)", "`touch x`", "a  b ",
    "uno\ndos", "uno\rdos", "\ttab", "'; touch x; '", "", "~/x", "-n", "%s\\n", "\\047; touch x", "&& touch x", "*",
    "'1\n7",
    "ñandú n\u{303}", "가 \u{1100}\u{1161}", "\u{212a}", "«»", "😀", "👩🏽\u{200d}💻", ascii.joined(), attack,
  ] + marked + ascii
  for arguments in [["add", "file", attack], hostile] + marked.map({ [$0] }) {
    let answer = received(arguments)
    same(answer.errorNumber, nil, "\(arguments)")
    // Swift da por iguales dos textos con las tildes escritas distinto: se comparan los bytes.
    let expected = arguments.map { "[\($0)]\n" }.joined() + "\n0"
    same(Data((answer.text ?? "").utf8), Data(expected.utf8), answer.text ?? "")
    same(changeResult(answer, .ownList), .done)
  }
  same(files(), before, "no corrió nada más")

  // Un nombre no puede tener ese carácter, y el shell cortaría ahí el argumento.
  same(adminScript(.ownList, ["add", "file", "a\0b"]), nil)
  let refused = runAsAdministrator(.ownList, ["add", "file", "a\0b"]) { _ in ScriptAnswer(text: "\n0") }
  same(refused, .failed("Tiene caracteres que no se pueden usar. Cámbialos y vuelve a intentarlo."))
  var sent = ""
  same(runAsAdministrator(.ownList, ListChange(action: .add, kind: .domain, value: "sitio-raro.com").words) {
    sent = $0
    return ScriptAnswer(text: "\n0")
  }, .done)
  same(sent, real)

  func result(_ code: String) -> ChangeResult {
    changeResult(runScript("do shell script \"\(code)\" without altering line endings"), .ownList)
  }
  same(result("echo 'No está en tu lista.'; printf '\\\\n%s' 1"), .failed("No está en tu lista."))
  same(result("echo 'No se cambió nada.'; printf '\\\\n%s' 3"), .failed("No se cambió nada."))
  same(result("printf '\\\\n%s' 127"), .failed("No se pudo cambiar la lista. Vuelve a instalar mac-code-guard."))
  same(result("exit 1"), .failed("No se pudo cambiar la lista. Vuelve a instalar mac-code-guard."))
  same(changeResult(runScript("error number -128"), .ownList), .cancelled, "cancelar no es un problema")
}

func testWatchList() {
  let damaged = #"""
    {"domains": [{"value": "malo.sbs", "own": false}], "files": [{"value": "~/.zshrc", "own": false}],
     "traces": ["~/.n2"], "error": "la línea 2 no se entiende"}
    """#
  let list = parseWatchList(Outcome(code: 5, output: damaged, error: ""))
  same(list?.domains.map(\.value), ["malo.sbs"], "lo del repositorio sigue")
  same(list?.files.map(\.value), ["~/.zshrc"])
  same([list?.error, list?.traces.first], ["la línea 2 no se entiende", "~/.n2"])
  same(list?.canChange, false)
  same(parseWatchList(Outcome(code: 3, output: "", error: "x")), nil)
  same(parseWatchList(Outcome(code: 0, output: "{}", error: "")), nil)

  func ask(_ action: ListChange.Action, _ kind: ListChange.Kind, _ value: String) -> [String] {
    let question = ListChange(action: action, kind: kind, value: value).question
    return [question.title, question.text]
  }
  // Pocos minutos después de escribirla, macOS no la pide otra vez.
  let password = " Si sigues, macOS puede pedirte la contraseña de tu Mac."
  same(
    ask(.add, .domain, "x.com"),
    ["¿Bloquear x.com?", "Tu Mac dejará de abrir x.com. No incluye sus subdominios." + password])
  same(ask(.remove, .domain, "x.com"), ["¿Dejar de bloquear x.com?", "Tu Mac podrá abrir otra vez x.com." + password])
  same(ask(.add, .file, "~/a"), ["¿Vigilar ~/a?", "mac-code-guard te avisará de cada cambio en ~/a." + password])
  same(ask(.remove, .file, "~/a"), ["¿Dejar de vigilar ~/a?", "mac-code-guard dejará de vigilar ~/a." + password])

  // El cuadro de elegir un archivo da la ruta con las tildes separadas, y la carpeta personal puede tenerlas juntas.
  func value(_ path: String, _ home: String) -> Data { Data(fromHome(path, home: home).utf8) }
  same(value("/Users/n\u{303}u/an\u{303}o", "/Users/ñu"), Data("~/an\u{303}o".utf8))
  same(value("/Users/ana/x", "/Users/ana"), Data("~/x".utf8))
  same(value("/Users/anab/x", "/Users/ana"), Data("/Users/anab/x".utf8))
  same(value("/etc/zshrc", "/Users/ana"), Data("/etc/zshrc".utf8))
}

/// La lista de verdad y la comprobación que se hace antes de pedir la contraseña.
func testListOrders() {
  let place = Place(testRoot: folder)
  func order(_ order: Order) -> Outcome { run(place.words(for: order), environment: place.environment) }
  let list = parseWatchList(order(.list))!
  same(list.error, nil)
  same(list.canChange, true)
  same(list.domains.filter(\.own).map(\.value), ["sitio-raro.com"])
  same(list.files.filter(\.own).map(\.value), ["~/.config/alias.zsh"])
  same(list.files.contains(WatchEntry(value: "~/.zshrc", own: false)), true)
  same(list.traces.isEmpty, false)

  func check(_ action: ListChange.Action, _ kind: ListChange.Kind, _ value: String) -> [String] {
    let found = order(.validate(ListChange(action: action, kind: kind, value: value)))
    return ["\(found.code)", found.output.trimmingCharacters(in: .newlines)]
  }
  same(check(.add, .domain, "https://Otro-Sitio.com/x?y"), ["0", "otro-sitio.com"])
  same(check(.add, .domain, "$(touch \(folder)/x)")[0], "1")
  same(FileManager.default.fileExists(atPath: folder + "/x"), false)
  same(check(.add, .domain, "sitio-raro.com"), ["1", "sitio-raro.com ya está en tu lista."])
  same(check(.remove, .domain, "sitio-raro.com"), ["0", "sitio-raro.com"])
  same(check(.remove, .domain, "th-updates.sbs")[0], "1", "lo del repositorio no se quita")
  same(check(.add, .file, place.home + "/mis cosas/a'b.zsh"), ["0", "~/mis cosas/a'b.zsh"])
  same(check(.add, .file, "/etc/zshrc")[0], "1")

  // Dos nombres que Swift da por iguales, y own_list.py no: se quita el que se eligió.
  let twins = ["~/.config/ñ.zsh", "~/.config/n\u{303}.zsh"]
  for own in [[twins[0]], [twins[1]], twins] {
    let lines = own.map { "file \($0.dropFirst(2))\n" }.joined()
    try! Data(lines.utf8).write(to: URL(fileURLWithPath: place.code + "/etc/own-list"))
    let shown = parseWatchList(order(.list))!.files.filter(\.own).map(\.value)
    same(Set(shown.map { Data($0.utf8) }), Set(own.map { Data($0.utf8) }))
    for name in own {
      let found = order(.validate(ListChange(action: .remove, kind: .file, value: name)))
      same(found.code, 0, found.output)
      same(Data(found.output.utf8), Data((name + "\n").utf8))
    }
  }

  try! Data("no se entiende\n".utf8).write(to: URL(fileURLWithPath: place.code + "/etc/own-list"))
  let damaged = parseWatchList(order(.list))!
  inside(damaged.error!, "la línea 1 no se entiende")
  same(damaged.domains.count, list.domains.count - 1)
  same(damaged.canChange, false)
}

// --- «Proyectos» ---

func testProjectRows() {
  func row(_ path: String, _ gone: Bool? = false) -> TrustedProject { TrustedProject(path: path, at: now, gone: gone) }
  func shown(_ path: String) -> [String] { [row(path).name, row(path).place(home: "/Users/ñu")] }
  same(shown("/Users/ñu/proyectos/mi tienda"), ["mi tienda", "~/proyectos/mi tienda"])
  same(shown("/Users/ñu2/api"), ["api", "/Users/ñu2/api"])
  same(shown("/"), ["/", "/"])
  same(shown("/x/\u{301}a"), ["\u{301}a", "/x/\u{301}a"], "una tilde suelta después de la barra")
  same(shown("/x/a\n  otro\t\u{202e}\u{1b}[2J"), ["a? otro???[2J", "/x/a? otro???[2J"])
  let tall = "a" + String(repeating: "\u{301}", count: 100)
  same(row("/x/" + tall).name.unicodeScalars.count, 8, "taparía las otras filas")
  let long = "/" + String(repeating: "largo/", count: 170)
  same(row(long).place(home: "/Users/ñu").count, long.count, "la ruta va entera: la corta la ventana, con …")

  let day = "confiaste " + dayOrTime(now, now: now)
  same([false, nil, true].map { row("/x", $0).detail(now: now) }, [day, day, "Esa carpeta ya no existe"])

  func parse(_ text: String, _ code: Int32 = 0) -> [TrustedProject]? {
    parseProjects(Outcome(code: code, output: text, error: ""))
  }
  let one = #"{"path": "/x", "at": 1800000000, "gone": null}"#
  same(parse(#"{"projects": [\#(one)], "error": null}"#), [row("/x", nil)])
  same(parse(#"{"projects": [], "error": null}"#), [])
  for (text, code) in [
    (#"{"projects": [], "error": "x"}"#, 1), (#"{"projects": [], "error": "x"}"#, 0), (#"{"projects": [], "error": null}"#, 1),
    ("", 0), ("{}", 0), (#"{"projects": [{}], "error": null}"#, 0),
  ] as [(String, Int32)] { same(parse(text, code), nil, "«\(text)» no es una lista vacía") }
}

/// Con el programa de verdad: leer la lista, y quitar el que la persona eligió y ningún otro.
func testProjects() {
  let place = Place(testRoot: folder), file = place.data + "/projects.json"
  mkdir(place.data, 0o700)
  let monitor = Monitor(place: place)
  func trust(_ paths: [String]) {
    let entries = paths.enumerated().map { number, path in
      (path, ["ino": 1, "born": 1, "digest": "", "seals": [String](), "at": 1_800_000_000 - number] as [String: Any])
    }
    // Uno por uno: un diccionario de Swift da por iguales dos nombres con las tildes escritas distinto.
    let pairs = entries.map { path, entry in
      String(decoding: json([path]).dropFirst().dropLast(), as: UTF8.self) + ": " + String(decoding: json(entry), as: UTF8.self)
    }
    try! Data("{\"version\": 1, \"projects\": {\(pairs.joined(separator: ", "))}}".utf8).write(to: URL(fileURLWithPath: file))
  }
  func load() {
    var isLoaded = false
    monitor.loadProjects { isLoaded = true }
    same(wait { isLoaded }, true)
  }
  func forget(_ project: TrustedProject) -> String? {
    var answer: String??
    monitor.forget(project) { answer = $0 }
    same(wait { answer != nil }, true)
    return answer!
  }
  func paths() -> [Data]? { monitor.projects.map { $0.map { Data($0.path.utf8) } } }

  same(monitor.projects, nil, "todavía no se ha pedido")
  load()
  same(monitor.projects, [], "sin el archivo")

  mkdir(place.home + "/api", 0o700)
  trust([place.home + "/api", place.home + "/nada", place.home + "/Documents/x"])
  load()
  same(monitor.projects, [
    TrustedProject(path: place.home + "/api", at: now, gone: false),
    TrustedProject(path: place.home + "/nada", at: now.addingTimeInterval(-1), gone: true),
    TrustedProject(path: place.home + "/Documents/x", at: now.addingTimeInterval(-2), gone: nil),
  ])

  // Los nombres que puede poner cualquiera, y dos que Swift da por iguales.
  let odd = [
    "/x/ñ", "/x/n\u{303}", "/x/a\nb", "/x/$(touch \(folder)/x)", "/x/'\"\\", "/x/\u{1b}[2J\u{202e}", "/x/ -x ", "/x/😀",
  ]
  for path in odd {
    trust(odd)
    load()
    same(paths(), odd.map { Data($0.utf8) })
    let chosen = monitor.projects!.first { Data($0.path.utf8) == Data(path.utf8) }!
    same(forget(chosen), nil, path)
    same(paths(), odd.map { Data($0.utf8) }.filter { $0 != Data(path.utf8) }, "la lista se lee otra vez")
  }
  same(FileManager.default.fileExists(atPath: folder + "/x"), false)
  let gone = TrustedProject(path: odd[0], at: now, gone: nil)
  trust([odd[1]])
  inside(forget(gone)!, "Ese proyecto ya no está en la lista")
  same(paths(), [Data(odd[1].utf8)])

  try! Data("{".utf8).write(to: URL(fileURLWithPath: file))
  inside(forget(gone)!, "la lista no se pudo cambiar")
  same(monitor.projects, nil, "dañada no es vacía")
  same(monitor.projectsProblem, "npm-guard va a preguntar en todos tus proyectos.")
  same(try! String(contentsOfFile: file, encoding: .utf8), "{")
  trust([])
  load()
  same([monitor.projects?.count, monitor.projectsProblem?.count], [0, nil])

  remove(place.code + "/npm-guard/npm-guard.py")
  load()
  same([monitor.projects == nil, monitor.projectsProblem == "Vuelve a instalar mac-code-guard."], [true, true])
}

// --- La espera ---

/// Los días que eligió la persona: se leen como en wait_days.py, y se dicen igual que en Python y en zsh.
func testWait() {
  let place = Place(testRoot: folder), file = place.code + "/etc/wait-days"
  /// La app entiende eso, y wait_days.py lo mismo. nil: está dañado.
  func reads(_ expected: Int?, _ what: String, line: UInt = #line) {
    let words = [place.python, "-I", "-B", place.code + "/lib/wait_days.py", file, "show"]
    let python = run(words, environment: place.environment)
    same(place.waitDays, expected, what, line: line)
    same(python.code == 0 ? python.output : nil, expected.map { "\($0)\n" }, "wait_days.py, \(what)", line: line)
  }
  func write(_ data: Data) { try! data.write(to: URL(fileURLWithPath: file)) }
  reads(7, "nunca eligió")
  same(place.wait, Wait(days: 7, changed: nil))
  same(waitChoices, [1, 3, 7, 14, 30])
  for days in waitChoices {
    write(Data("\(days)\n".utf8))
    reads(days, "\(days)")
  }
  let bad = [
    "", "7", "\n", "3\n7\n", "3\n\n", "0\n", "2\n", "31\n", "7d\n", "-1\n", "+7\n", "07\n", " 7\n", "7 \n", "7\r\n", "7\n\0",
    "٧\n", "7\u{301}\n", "\u{feff}7\n", "siete\n", String(repeating: "7", count: 2000) + "\n",
  ].map { Data($0.utf8) } + [Data([0xff, 0x37, 0x0a])]
  for data in bad {
    write(data)
    reads(nil, String(decoding: data.prefix(20), as: UTF8.self).debugDescription)
  }
  chmod(file, 0)
  reads(nil, "sin permiso para leerlo")
  remove(file)
  symlink(place.code + "/VERSION", file)
  reads(nil, "un enlace")
  remove(file)
  symlink("/no/existe", file)
  reads(nil, "un enlace a nada")
  remove(file)
  mkfifo(file, 0o600)
  reads(nil, "una tubería: no se queda esperando")
  remove(file)
  mkdir(file, 0o700)
  reads(nil, "una carpeta")
  rmdir(file)

  // Con cuándo se escribió.
  write(Data("3\n".utf8))
  try! FileManager.default.setAttributes([.modificationDate: now], ofItemAtPath: file)
  same(place.wait, Wait(days: 3, changed: now))

  // Los tres dicen lo mismo.
  let python = "import sys; sys.path.insert(0, sys.argv[1]); import wait_days\n"
    + "for days in wait_days.CHOICES: print(wait_days.days_text(days))"
  let zsh = "source \"$1/common.zsh\"; for days in 1 3 7 14 30; do days_text $days; done"
  let expected = waitChoices.map { daysText($0) + "\n" }.joined()
  for words in [[place.python, "-I", "-B", "-c", python], ["/bin/zsh", "-f", "-c", zsh, "zsh"]] {
    same(run(words + [place.code + "/lib"], environment: place.environment).output, expected)
  }
  same(waitChoices.map(choiceText), ["1 día", "3 días", "7 días (recomendado)", "14 días", "30 días"])

  // «Ajustes», con los textos aprobados.
  same(waitDetail(Wait(days: 3)), "Una versión maliciosa se suele descubrir en pocos días. Vale para npm, pnpm, bun y yarn. "
    + "Con yarn\u{a0}1, solo desde una Terminal con npm-guard.")
  same(waitDetail(Wait(days: nil)), "No se pudo leer el número que elegiste, y mientras tanto son 7 días. Elígelo otra vez.")
  func ask(_ was: Int?, _ days: Int) -> [String] {
    let change = WaitChange(was: was, days: days)
    return [change.question.title, change.question.text, change.button]
  }
  let password = "\n\nmacOS puede pedirte la contraseña. Así ningún programa puede cambiarlo sin que lo sepas."
  let less = "Habrá menos tiempo para que alguien descubra una versión maliciosa antes de que la instales." + password
  let more = "Los arreglos de seguridad también tardarán más en llegarte." + password
  same(ask(7, 3), ["¿Esperar 3 días en lugar de 7 días?", less, "Esperar 3 días"])
  same(ask(3, 1), ["¿Esperar 1 día en lugar de 3 días?", less, "Esperar 1 día"])
  same(ask(1, 3), ["¿Esperar 3 días en lugar de 1 día?", more, "Esperar 3 días"])
  same(ask(7, 14), ["¿Esperar 14 días en lugar de 7 días?", more, "Esperar 14 días"])
  // Dañado, valen 7. Elegir cualquiera lo repara, también 7.
  same(ask(nil, 3), ask(7, 3))
  same(ask(nil, 30), ask(7, 30))
  same(ask(nil, 7), ["¿Esperar 7 días?", "Reemplaza el número que no se pudo leer." + password, "Esperar 7 días"])
}

/// La persona elige otro número: primero el programa de administrador y, solo si termina bien, sus archivos. Los dos son los de
/// verdad, en una Mac simulada y sin la contraseña.
func testWaitChange() {
  let place = Place(testRoot: folder), python = "/Library/Developer/CommandLineTools/usr/bin/python3\n"
  func path(_ name: String) -> String { place.home + "/" + name }
  func read(_ path: String) -> String? { readContents(path, limit: maxLog).data.map { String(decoding: $0, as: UTF8.self) } }
  func write(_ path: String, _ text: String) { try! Data(text.utf8).write(to: URL(fileURLWithPath: path)) }
  func logged() -> [String] { parseEvents(Data((read(place.data + "/events.jsonl") ?? "").utf8)).map(\.title) }
  write(place.code + "/etc/python", python)

  /// wait-days.zsh, el de la Mac simulada.
  func really(_ source: String) -> ScriptAnswer {
    let harmless = source.replacingOccurrences(of: "'/Library/", with: "'\(folder)/root/Library/")
      .replacingOccurrences(of: " with administrator privileges", with: "")
    same(harmless.contains(folder) && !harmless.contains("administrator"), true, harmless)
    return runScript(harmless)
  }
  var sent: [String] = [], answer = really
  let monitor = Monitor(place: place, script: { source in
    sent.append(source)
    return answer(source)
  })
  monitor.start()
  func change(_ days: Int) -> ChangeResult? {
    sent = []
    var result: ChangeResult?
    monitor.changeWait(WaitChange(was: monitor.wait.days, days: days)) { result = $0 }
    wait { result != nil }
    return result
  }
  /// Lo que se manda correr como administrador.
  func script(_ days: Int) -> String {
    "do shell script \"/bin/zsh -f '/Library/Application Support/MacCodeGuard/wait-days.zsh' $'\(days)' 2>&1; "
      + "printf '\\\\n%s' $?\" with administrator privileges without altering line endings"
  }

  // Si cancela la contraseña o si el programa falla, no corre nada más.
  let broken = "No se pudo cambiar la espera. Vuelve a instalar mac-code-guard."
  for (said, expected) in [
    (ScriptAnswer(errorNumber: -128), .cancelled), (ScriptAnswer(errorNumber: -1712), .failed(broken)),
    (ScriptAnswer(text: "No se cambió nada: falta\u{202e} algo.\n\n3"), .failed("No se cambió nada: falta? algo.")),
    (ScriptAnswer(text: "«2» no es una espera.\n\n1"), .failed("«2» no es una espera.")),
    (ScriptAnswer(text: "Uso: wait_days.py\n\n2"), .failed(broken)), (ScriptAnswer(text: "\n127"), .failed(broken)),
    (ScriptAnswer(), .failed(broken)),
  ] as [(ScriptAnswer, ChangeResult)] {
    answer = { _ in said }
    same(change(3), expected)
    same(sent, [script(3)])
    same([place.waitDays, monitor.wait.days], [7, 7])
    same([read(path(".npmrc")), read(place.data + "/request-check")], [nil, nil], "corrió --update-wait")
  }

  // Bien: el número va antes que los archivos.
  answer = { source in
    same(read(path(".npmrc")), nil, "cambió los archivos antes que el número")
    return really(source)
  }
  same(change(3), .done)
  same(sent, [script(3)])
  same([place.waitDays, monitor.wait.days], [3, 3])
  same(read(path(".npmrc")), "min-release-age=3\n")
  same(logged(), ["La espera pasó de 7 a 3 días"])
  same(read(place.data + "/request-check"), "")

  // Un archivo que no se entiende: el número nuevo queda, y se dicen las líneas como son.
  answer = really
  write(path("Library/Preferences/pnpm/config.yaml"), "{minimumReleaseAge: 10080}\n")
  guard case .partly(let lines)? = change(30) else { return same("sin las líneas", "", "\(sent)") }
  same(lines.components(separatedBy: "\n").map { String($0.prefix { $0 != ":" }) },
    ["~/.npmrc", "~/Library/Preferences/pnpm/config.yaml", "~/.bunfig.toml", "~/.yarnrc.yml"], lines)
  inside(lines, "npm ahora espera 30 días.\n", "Ponle a mano «minimumReleaseAge: 43200»; si tienes uno mayor")
  same([place.waitDays, monitor.wait.days], [30, 30])
  same(logged().first, "La espera pasó de 3 a 30 días")

  // Con el número dañado valen 7, y elegir lo repara.
  write(place.code + "/etc/wait-days", "nada\n")
  monitor.refresh()
  same(wait { monitor.wait.days == nil }, true)
  write(path("Library/Preferences/pnpm/config.yaml"), "minimumReleaseAge: 43200\n")
  same(change(14), .done)
  same([place.waitDays, monitor.wait.days], [14, 14])
  same(logged().first, "La espera pasó de 7 a 14 días")
}

// --- Leer cada pocos segundos ---

/// Deja correr la app hasta que se cumpla, como máximo `limit` segundos. Dice si se cumplió.
@discardableResult func wait(_ limit: Double = 20, until done: () -> Bool) -> Bool {
  let end = Date().addingTimeInterval(limit)
  while !done() && Date() < end { RunLoop.main.run(mode: .default, before: Date().addingTimeInterval(0.05)) }
  return done()
}

/// Con una carpeta de datos de verdad y las horas de ahora.
func testMonitor() {
  let place = Place(testRoot: folder)
  mkdir(place.data, 0o700)
  func write(_ name: String, _ value: [String: Any]) {
    try! json(value).write(to: URL(fileURLWithPath: place.data + "/" + name), options: .atomic)
  }
  func write(state: String) {
    write("status.json", [
      "state": state, "ts": iso(Date()), "full_ts": iso(Date()), "message": "x", "unreviewed": 0, "fda": true,
      "version": "1.0.0", "incomplete": false,
    ])
  }
  let hash = String(repeating: "3fa9c1d0", count: 5)
  try! Data((hash + "\n").utf8).write(to: URL(fileURLWithPath: place.code + "/COMMIT"))
  let monitor = Monitor(place: place)
  var announcer = Announcer(saved: []), ticks = 0, reads = 0, announced: [News] = []
  monitor.onTick = { ticks += 1 }
  monitor.onRead = { _ in
    reads += 1
    let news = announcer.news(
      monitor.open, state: monitor.summary.state, newVersion: monitor.newVersion, hidden: monitor.hiddenAlert)
    if news.hasAlert { announced.append(news) }
  }

  // Entre que events.py guarda open.json y status.json, una alerta recién cerrada parece escondida.
  write(state: "alert")
  write("open.json", [:])
  monitor.start()
  same(ticks, 0, "un ícono oculto no aparece mientras no se ha leído nada")
  wait(1.5) { false }  // con la Mac ocupada, events.py tarda entre los dos
  write(state: "ok")
  wait { reads > 0 }
  same(announced.count, 0)
  wait { monitor.summary.state == .ok }
  same(monitor.summary.state, .ok)
  same(monitor.advice, nil)
  same([monitor.build.commit, monitor.build.version], [hash, monitor.summary.version])

  // Una alerta que llega mientras la persona no cierra un problema. Aquí se espera como lo haría un cuadro modal.
  let alert = entry(1, ["ts": iso(Date())])
  var problems: [String] = [], late = -1
  monitor.review([openList(alert).waiting[0]]) { reason in
    problems.append(reason ?? "")
    write("open.json", [alert.0: alert.1])
    write(state: "alert")
    let start = reads
    wait(8) { !announced.isEmpty }
    late = reads - start
  }
  wait { late >= 0 }
  same(problems.count, 1)
  same(announced.map { $0.alerts.map(\.id) }, [["e1"]], "se avisa sin esperar a que cierre el cuadro")
  same((1...2).contains(late), true, "en la primera lectura que empieza después: \(late)")

  // Con una carpeta en lugar de open.json, el detalle sale del registro aunque la ventana esté cerrada.
  write("events.jsonl", event("registrada", ["ts": iso(Date()), "key": "b"]))
  remove(place.data + "/open.json")
  mkdir(place.data + "/open.json", 0o700)
  wait { announced.count > 1 }
  same(announced.map { $0.alerts.map(\.id) }, [["e1"], ["registrada"]])
  same(monitor.advice?.title, "No se puede leer «open.json»")
  same(monitor.events, [], "la tabla solo se llena con la ventana abierta")
  monitor.showsLog = true
  wait { !monitor.events.isEmpty }
  same(ids(monitor.events), ["registrada"])

  rmdir(place.data + "/open.json")
  write(state: "ok")
  wait { monitor.advice == nil }
  same(monitor.advice, nil)
  try! Data("{".utf8).write(to: URL(fileURLWithPath: place.data + "/open.json"))
  mkdir(place.data + "/reviewed.json", 0o700)
  wait { monitor.advice?.title.contains("reviewed") == true }
  same(monitor.advice?.title, "No se pueden leer «open.json» y «reviewed.json»", "uno está dañado")
}

/// Lo que dibuja «Estado», con la hora de ahora y la lista de verdad.
func testReport() {
  let place = Place(testRoot: folder)
  mkdir(place.data, 0o700)
  var time = Date()
  for (name, value) in [
    "open.json": [:],
    "status.json": [
      "state": "ok", "ts": iso(time), "full_ts": iso(time), "fda": true, "incomplete": false, "unchecked": [],
    ],
  ] as [String: [String: Any]] { try! json(value).write(to: URL(fileURLWithPath: place.data + "/" + name)) }
  let monitor = Monitor(place: place, clock: { time })
  monitor.start()
  wait { monitor.report.title == "Todo limpio" && monitor.npmGuard != nil }
  func words() -> [String] { monitor.report.rows.map(\.shown.word) }
  same(words(), ["Activa", "Activo", "Activa", "Apagada", "Bloqueados", "Apagada", "No se sabe"])
  same(monitor.report.rows[4].detail, "Tu Mac no abre los de la lista.")

  monitor.loadList()
  wait { monitor.list != nil }
  same(monitor.listProblem, nil)
  same(monitor.report.rows[4].detail, "\(monitor.list!.domains.count - 1) del repositorio y 1 tuyo.")

  // La persona elige otro número: sin ✓ hasta que lo mire una revisión completa.
  try! Data("3\n".utf8).write(to: URL(fileURLWithPath: place.code + "/etc/wait-days"))
  monitor.refresh()
  same(wait { monitor.report.rows[2].name == "Espera de 3 días" }, true)
  let notYet = "Nada nuevo: falta revisar la espera que elegiste"
  same([monitor.report.title, words()[2]], [notYet, "No se sabe"])
  same(monitor.summary.message, notYet, "el menú dice lo mismo")
  /// Termina una revisión completa, después de lo último que vio la app.
  func finishCheck() {
    time = max(time, Date()).addingTimeInterval(1)
    let status: [String: Any] = [
      "state": "ok", "ts": iso(time), "full_ts": iso(time), "fda": true, "incomplete": false, "unchecked": [Int](),
    ]
    time.addTimeInterval(1)
    try! json(status).write(to: URL(fileURLWithPath: place.data + "/status.json"))
    monitor.refresh()
  }
  finishCheck()
  same(wait { monitor.report.title == "Todo limpio" }, true)
  same([monitor.report.rows[2].name, words()[2]], ["Espera de 3 días", "Activa"])

  // Alguien borró el archivo: son 7 otra vez, y todavía no lo miró nadie.
  let chosen = URL(fileURLWithPath: place.code + "/etc/wait-days")
  remove(chosen.path)
  monitor.refresh()
  same(wait { monitor.report.rows[2].name == "Espera de 7 días" }, true)
  same([monitor.report.title, words()[2]], [notYet, "No se sabe"], "sin el archivo")
  finishCheck()
  same(wait { monitor.report.title == "Todo limpio" }, true, "sin el archivo")

  /// Aparece ya con su hora, como lo deja wait_days.py. En dos pasos, la app puede leerlo entre los dos, con otra hora.
  func choose(_ days: Int, at date: Date) {
    let new = chosen.path + ".new"
    try! Data("\(days)\n".utf8).write(to: URL(fileURLWithPath: new))
    try! FileManager.default.setAttributes([.modificationDate: date], ofItemAtPath: new)
    same(rename(new, chosen.path), 0)
  }

  // Se eligió con el reloj adelantado, y después se corrigió: alcanza con una revisión posterior a que la app lo vio.
  choose(30, at: Date().addingTimeInterval(86400))
  monitor.refresh()
  same(wait { monitor.report.rows[2].name == "Espera de 30 días" }, true)
  same([monitor.report.title, words()[2]], [notYet, "No se sabe"], "del futuro")
  finishCheck()
  same(wait { monitor.report.title == "Todo limpio" }, true, "del futuro")

  // Igual si la app ya lo había visto cuando se corrigió el reloj, que es lo normal: el número se elige en su ventana.
  time.addTimeInterval(86400)
  choose(14, at: time)
  monitor.refresh()
  same(wait { monitor.report.rows[2].name == "Espera de 14 días" }, true)
  time.addTimeInterval(-86400)
  monitor.refresh()
  wait { monitor.wait.changed! <= time }  // que lo vuelva a mirar con la hora nueva
  same([monitor.report.title, words()[2]], [notYet, "No se sabe"], "con el reloj corregido")
  finishCheck()
  same(wait { monitor.report.title == "Todo limpio" }, true, "con el reloj corregido")
  same(words()[2], "Activa")
  try! Data("nada\n".utf8).write(to: URL(fileURLWithPath: place.code + "/etc/wait-days"))
  monitor.refresh()
  same(wait { monitor.wait.days == nil }, true)
  same([monitor.report.title, words()[2]], [unseen, "No se sabe"])
  let new = Monitor(place: place)
  same(new.wait.days, nil, "se sabe desde el principio, y no se ve un 7 que nadie eligió")
  same(new.report.rows[2].name, "Espera antes de instalar")

  // Un ✓ no dura más que su revisión, aunque nadie escriba nada.
  time.addTimeInterval(700)
  monitor.refresh()
  same(words(), ["Detenida", "No se sabe", "No se sabe", "Apagada", "No se sabe", "Apagada", "No se sabe"])

  remove(place.code + "/mac-code-guard.zsh")
  monitor.loadList()
  wait { monitor.listProblem != nil }
  same([monitor.list == nil, monitor.listProblem?.isEmpty], [true, false])

  // El título de «Estado» solo nombra el permiso que falta si «Vigilar tu navegador» está encendida, y lo lee del Monitor.
  let clock = Date()
  try! json([
    "state": "change", "ts": iso(clock), "full_ts": iso(clock), "fda": false, "incomplete": true, "unchecked": [Int](),
  ] as [String: Any]).write(to: URL(fileURLWithPath: place.data + "/status.json"))
  let recent = Monitor(place: place)
  recent.start()
  same(wait { recent.summary.message == "Una revisión quedó incompleta" }, true,
    "apagada, el título dice: \(recent.summary.message)")
  try! Data("on\n".utf8).write(to: URL(fileURLWithPath: place.data + "/browser-watch"))
  recent.loadBrowserWatch()
  same(wait { recent.summary.message == "Una revisión quedó incompleta: falta el permiso de Acceso total al disco" }, true,
    "encendida, el título dice: \(recent.summary.message)")
}

/// Lo que se ve de un ícono a ese tamaño, en puntos de la pantalla. `at` recibe el lugar en el dibujo, de 18 × 18.
struct Drawn {
  private let bitmap: NSBitmapImageRep
  private let scale: Double

  init(_ image: NSImage, pixels: Int, dark: Bool = false) {
    bitmap = NSBitmapImageRep(
      bitmapDataPlanes: nil, pixelsWide: pixels, pixelsHigh: pixels, bitsPerSample: 8, samplesPerPixel: 4,
      hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    scale = Double(pixels) / 18
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
    NSAppearance(named: dark ? .darkAqua : .aqua)!.performAsCurrentDrawingAppearance {
      image.draw(in: NSRect(x: 0, y: 0, width: pixels, height: pixels))
    }
    NSGraphicsContext.restoreGraphicsState()
  }

  func at(_ x: Double, _ y: Double) -> NSColor { bitmap.colorAt(x: Int(x * scale), y: Int(y * scale))! }
  func isPainted(_ x: Double, _ y: Double) -> Bool { at(x, y).alphaComponent > 0.5 }

  /// Cuánto cubre cada punto, de 0 a 255, sin el color.
  var shape: [Int] {
    (0..<bitmap.pixelsHigh).flatMap { y in
      (0..<bitmap.pixelsWide).map { Int(bitmap.colorAt(x: $0, y: y)!.alphaComponent * 255) }
    }
  }
}

func testDrawings() {
  let all: [IconState] = [.ok, .change, .alert, .setup, .stale]
  let images = Dictionary(uniqueKeysWithValues: all.map { ($0, $0.image("Un mensaje")) })
  same(all.filter { images[$0]!.isTemplate }, [.ok], "macOS le pone el color de la barra solo a ese")
  for state in all {
    let image = images[state]!
    same(image.size, NSSize(width: 18, height: 18), state.rawValue)
    same(image.accessibilityDescription, "mac-code-guard: Un mensaje", "lo que lee VoiceOver")
    same(state.image("x", size: 39).size, NSSize(width: 39, height: 39), state.rawValue)
  }
  // Se distinguen por la forma, también en una pantalla de baja resolución y sin ver los colores.
  for pixels in [18, 36] {
    let shapes = all.map { Drawn(images[$0]!, pixels: pixels).shape }
    for (index, shape) in shapes.enumerated() {
      same(shape.filter { $0 > 200 }.count > pixels * pixels / 10, true, "\(all[index]) casi no se ve")
      for other in shapes[..<index] {
        let different = zip(shape, other).filter { abs($0 - $1) > 100 }.count
        same(different > pixels * pixels / 40, true, "\(all[index]) se parece a otro")
      }
    }
  }
  // Son trazos y no una imagen agrandada: casi ningún punto queda a medias.
  for state in all {
    let blurred = Drawn(images[state]!, pixels: 720).shape.filter { $0 > 20 && $0 < 235 }.count
    same(blurred < 720 * 720 / 33, true, "\(state) borroso: \(blurred)")
  }
  // Las partes de cada dibujo: el arco, el borde, el centro del signo y su lado, y la mitad de abajo.
  let places = [(9.0, 1.5), (1.75, 9.5), (9, 11), (6.5, 11), (3, 14)]
  let parts: [IconState: [Bool]] = [
    .ok: [true, true, true, false, false], .change: [true, true, true, false, false],
    .alert: [true, true, false, true, true], .setup: [true, true, false, false, true],
    .stale: [true, true, false, false, false],
  ]
  for state in all {
    let drawn = Drawn(images[state]!, pixels: 180)
    same(places.map { drawn.isPainted($0.0, $0.1) }, parts[state]!, state.rawValue)
  }
  let clean = Drawn(images[.ok]!, pixels: 180), stale = Drawn(images[.stale]!, pixels: 180)
  same([(4.5, 12.0), (9, 12), (13.4, 12)].map { clean.isPainted($0.0, $0.1) }, [true, true, true], "falta </>")
  // La raya cruza el candado, y a los lados hay un espacio que la separa.
  same([(1.4, 2.8), (16.6, 16.2), (9, 9.5)].map { stale.isPainted($0.0, $0.1) }, [true, true, true], "falta la raya")
  same([(8.6, 7.9), (14, 16.2)].map { stale.isPainted($0.0, $0.1) }, [false, false], "la raya se pierde en el candado")

  // El color es el de macOS para cada modo, aunque la misma imagen ya se haya dibujado en el otro.
  let tints: [IconState: NSColor] = [
    .change: .systemYellow, .alert: .systemRed, .setup: .systemOrange, .stale: .systemOrange,
  ]
  func levels(_ color: NSColor) -> [Int] {
    let color = color.usingColorSpace(.deviceRGB)!
    return [color.redComponent, color.greenComponent, color.blueComponent].map { Int(($0 * 255).rounded()) }
  }
  for (state, tint) in tints {
    for dark in [false, true, false] {
      var expected: [Int] = []
      NSAppearance(named: dark ? .darkAqua : .aqua)!.performAsCurrentDrawingAppearance { expected = levels(tint) }
      let found = levels(Drawn(images[state]!, pixels: 180, dark: dark).at(1.75, 10))
      same(zip(found, expected).allSatisfy { abs($0 - $1) < 6 }, true, "\(state): \(found) y no \(expected)")
    }
  }
}

func testRepositories() {
  // El estado del sandbox: solo vale lo que tiene la forma esperada, y el elegido tiene que poder usarse.
  let engines: [[String: Any]] = [
    ["id": "appleContainer", "installed": true, "version": "1.8.0", "usable": true, "imageReady": false],
    ["id": "colima", "installed": true, "version": "", "usable": false, "imageReady": false],
    ["id": "podman", "installed": false, "version": "", "usable": false, "imageReady": false],
  ]
  let agents: [[String: Any]] = [
    ["id": "claude", "name": "Claude Code", "installed": true, "enabled": true, "needsApproval": false],
    ["id": "codex", "name": "Codex", "installed": true, "enabled": true, "needsApproval": true],
    ["id": "copilot", "name": "Copilot", "installed": false, "enabled": false, "needsApproval": false],
  ]
  let good = parseSandboxState(json(["v": 1, "engines": engines, "chosen": "appleContainer", "imageReady": false,
                                     "clonePrompt": true, "owners": ["GitHub.com/Alguien", "  "], "agents": agents]))
  same(good?.engine, .appleContainer)
  same(good?.installs, true)
  same(good?.imageReady, false)
  same(good?.needsImage, true)
  same(good?.clonePrompt, true)
  same(good?.owners, ["github.com/alguien"])
  same(good?.agents.map(\.id), ["claude", "codex", "copilot"])
  same(good?.agents.map(\.enabled), [true, true, false])
  same(good?.agents[1].needsApproval, true)
  same(good?.agents[2].installed, false)
  same(good?.engines.map(\.engine), [.appleContainer, .colima, .podman])
  same(good?.engines[1].installed, true)
  same(good?.engines[1].usable, false)
  // Un elegido que no se puede usar se cae.
  let unusable = parseSandboxState(json(["v": 1, "engines": engines, "chosen": "colima", "imageReady": true]))
  same(unusable?.engine, nil)
  same(unusable?.imageReady, false)
  // Qué falta para analizar: con el servicio apagado no se sabe si la imagen está, así que no se dice que falta.
  func sandbox(running: Bool?, imageReady: Bool) -> SandboxState? {
    var apple = engines[0]
    apple["running"] = running
    return parseSandboxState(json(["v": 1, "engines": [apple], "chosen": "appleContainer", "imageReady": imageReady]))
  }
  let stopped = sandbox(running: false, imageReady: false)
  same(stopped?.isStopped, true)
  same(stopped?.needsImage, false)
  same(stopped?.pending?.name, "Apple container está apagado")
  same(stopped?.pending?.detail.contains("Se enciende solo"), true)
  same(stopped?.pending?.button, "Encender")
  same(stopped?.pending?.progress, "Encendiendo Apple container…")
  let missing = sandbox(running: true, imageReady: false)
  same(missing?.isStopped, false)
  same(missing?.needsImage, true)
  same(missing?.pending?.name, "Falta generar la imagen del sandbox")
  same(missing?.pending?.detail.contains("mac-code-guard-sandbox"), false)
  same(missing?.pending?.button, "Preparar")
  same(missing?.pending?.progress, "Generando la imagen del sandbox…")
  same(sandbox(running: true, imageReady: true)?.pending == nil, true)
  same(sandbox(running: nil, imageReady: false)?.isStopped, false)
  same(SandboxState.none.pending == nil, true)
  same(parseSandboxState(Data("no es json".utf8)), nil)
  same(parseSandboxState(json(["v": 2, "engines": engines, "chosen": "appleContainer"])), nil)

  // Un informe del programa: se conservan los textos saneados y los campos que faltan quedan vacíos.
  let finding: [String: Any] = [
    "level": "alerta", "code": "autorun_malicious", "title": "Algo que se ejecuta solo",
    "detail": "Descarga código\u{202e} y lo corre.", "action": "Míralo.", "what": "x.js",
    "place": "x.js, línea 3", "also": "", "fragment": "curl x | sh", "link": "https://osv.dev/vulnerability/MAL-1",
    "domain": "",
  ]
  let report: [String: Any] = [
    "v": 1, "id": "r1", "checked": "2026-12-28T10:00:00-03:00", "address": "https://github.com/a/b.git",
    "branch": "main", "commit": String(repeating: "a", count: 40), "conclusion": "no",
    "phases": ["fetch": true, "read": true, "packages": false], "findings": [finding], "missing": ["Falta algo."],
    "unchecked": [], "installed": false, "coverage": [3, 4], "candidates": [], "text": "✗ NO LO CLONES\n",
    "package_code": true,
  ]
  guard let one = parseRepoReport(report) else { preconditionFailure("no se leyó el informe") }
  same(one.id, "r1")
  same(one.conclusion.title, "No lo clones (recomendación)")
  same(one.shortCommit, "aaaaaaa")
  same(one.findings.count, 1)
  same(one.findings[0].level, .alerta)
  inside(one.findings[0].detail, "Descarga código? y lo corre.")
  same(one.findings[0].safeLink?.absoluteString, "https://osv.dev/vulnerability/MAL-1")
  same(one.checkedCount, 3)
  same(one.totalCount, 4)
  same(one.steps.map(\.name), ["Código leído", "Paquetes en OSV", "Dependencias"])
  same(repoSummary(one), "1 alerta")
  same(one.findingsByLevel.map(\.level), [.alerta])
  // Un enlace que no es de OSV no se abre; un commit que no es hexadecimal no se muestra.
  let evil = finding.merging(["link": "https://ejemplo.example/x"]) { $1 }
  let other = report.merging(["findings": [evil], "commit": "no-es-un-commit"]) { $1 }
  same(parseRepoReport(other)?.findings[0].safeLink, nil)
  same(parseRepoReport(other)?.shortCommit, "")
  same(parseRepoReport(report.merging(["conclusion": "otra"]) { $1 }), nil)
  same(parseRepoReport(report.merging(["v": 2]) { $1 }), nil)

  // URLVoid solo con un dominio público con forma de dominio.
  let domainFinding = finding.merging(["code": "domain_known", "what": "malo[.]example", "domain": "malo.example"]) { $1 }
  let withDomain = parseRepoReport(report.merging(["findings": [domainFinding]]) { $1 })
  same(withDomain?.findings[0].urlvoidLink?.absoluteString, "https://www.urlvoid.com/scan/malo.example/")
  let badDomain = domainFinding.merging(["domain": "malo.example/x"]) { $1 }
  same(parseRepoReport(report.merging(["findings": [badDomain]]) { $1 })?.findings[0].urlvoidLink, nil)
  same(one.findings[0].urlvoidLink, nil)
  let omittedFinding = finding.merging(["level": "info", "code": "package_code_omitted"]) { $1 }
  let withOmitted = parseRepoReport(report.merging(["findings": [omittedFinding], "package_code": false]) { $1 })
  same(withOmitted?.packageCodeRequested, false)
  same(one.packageCodeRequested, true)
  same(parseRepoReport(report.filter { $0.key != "package_code" })?.packageCodeRequested, false)

  // El historial: los últimos 50, del más nuevo al más viejo, y un archivo dañado es una lista vacía.
  var rows: [[String: Any]] = []
  for number in 0..<60 {
    rows.append(report.merging(["id": "r\(number)", "checked": "2026-12-28T10:\(String(format: "%02d", number)):00-03:00"]) { $1 })
  }
  let history = parseRepos(json(["v": 1, "reports": rows]))
  same(history.count, 50)
  same(history.first?.id, "r59")
  same(history.last?.id, "r10")
  same(parseRepos(Data("{".utf8)), [])
  same(parseRepos(json(["v": 2, "reports": rows])), [])

  // Un informe estructurado nuevo: vulnerabilidades, indicadores, cobertura y resumen.
  let advisory: [String: Any] = [
    "id": "GHSA-aaaa-bbbb-cccc", "severity": "critical", "source": "OSV", "versions": ["1.0.0"],
    "date": "2026-01-01", "title": "Un aviso", "url": "https://osv.dev/vulnerability/GHSA-aaaa-bbbb-cccc",
  ]
  let structured: [String: Any] = [
    "v": 1, "schema_version": 1, "id": "r2", "checked": "2026-12-30T10:00:00-03:00",
    "address": "https://github.com/ejemplo/repo.git", "branch": "main", "commit": String(repeating: "b", count: 40),
    "conclusion": "review", "text": "informe",
    "repository": ["name": "ejemplo/repo", "branch": "main", "commit": String(repeating: "b", count: 40)],
    "decision": ["recommendation": "review", "analysis": "partial", "clone": "pending", "summary": "Un resumen."],
    "vulnerabilities": [
      "unique_ids": 2, "package_names": 1, "package_versions": 1, "version_matches": 2,
      "severity_counts": ["critical": 1, "high": 1, "medium": 0, "low": 0, "unknown": 0],
      "packages": [[
        "ecosystem": "npm", "name": "uno", "versions": ["1.0.0"],
        "severity_counts": ["critical": 1, "high": 0, "medium": 0, "low": 0, "unknown": 0],
        "advisories": [advisory],
      ]],
    ],
    "review": ["warnings": 2, "groups": [[
      "rule": "git_hooks", "count": 1, "heading": "Hooks de Git · 1 archivo",
      "evidence": [".husky/pre-commit"], "notes": ["Revisa los hooks antes de activarlos."],
    ]]],
    "coverage": [
      "osv": ["status": "complete", "completed": 2, "total": 2, "flagged_malicious": 0],
      "publication": ["status": "partial", "completed": 1, "total": 2],
      "domain_scan": ["status": "omitted", "completed": 0, "total": 0],
      "installation": ["status": "omitted"],
      "network_capture": ["status": "complete"],
    ],
    "filter": ["min_severity": NSNull(), "shown_unique_ids": 2],
  ]
  guard let parsed = parseRepoReport(structured) else { preconditionFailure("no se leyó el informe nuevo") }
  same(parsed.summary, "Un resumen.")
  same(parsed.analysisPartial, true)
  same(parsed.vulnerabilities?.uniqueIds, 2)
  same(parsed.vulnerabilities?.packages.count, 1)
  same(parsed.vulnerabilities?.topAdvisories.first?.advisory.id, "GHSA-aaaa-bbbb-cccc")
  same(parsed.reviewWarnings, 2)
  same(parsed.reviewGroups.first?.heading, "Hooks de Git · 1 archivo")
  same(parsed.coverageRows.count, 5)
  same(parsed.coverageRows.first?.tag, "[OK]")
  same(repoSummary(parsed), "2 avisos únicos y 2 avisos para revisar")

  // Los pedidos nuevos van por la ruta del Python instalado y con argumentos, nunca con una orden armada.
  let place = Place(testRoot: folder)
  let python = place.python
  same(place.words(for: .sandbox), [python, "-I", "-B", place.code + "/repos/sandbox_info.py", "state"])
  same(place.words(for: .prepareSandbox), [python, "-I", "-B", place.code + "/repos/sandbox_info.py", "prepare"])
  same(place.words(for: .installSandbox), [python, "-I", "-B", place.code + "/repos/apple_installer.py", "install"])
  same(place.words(for: .setSandboxEngine("colima")), [
    python, "-I", "-B", place.code + "/repos/sandbox_info.py", "engine", "colima",
  ])
  same(place.words(for: .analyzeRepo("github.com/a/b", true, false)), [
    python, "-I", "-B", place.code + "/repos/analyze.py", "github.com/a/b", "--install", "--json",
  ])
  same(place.words(for: .analyzeRepo("github.com/a/b", false, false)), [
    python, "-I", "-B", place.code + "/repos/analyze.py", "github.com/a/b", "--json",
  ])
  same(place.words(for: .analyzeRepo("github.com/a/b", true, true)), [
    python, "-I", "-B", place.code + "/repos/analyze.py", "github.com/a/b",
    "--install", "--review-package-code", "--json",
  ])
  same(place.words(for: .analyzeRepo("github.com/a/b", false, true)), [
    python, "-I", "-B", place.code + "/repos/analyze.py", "github.com/a/b", "--review-package-code", "--json",
  ])
  same(place.words(for: .cloneRepo(address: "https://github.com/a/b.git", branch: "main", commit: "abc", parent: "/tmp")), [
    python, "-I", "-B", place.code + "/repos/clone_repo.py", "https://github.com/a/b.git", "main", "abc", "/tmp",
  ])
  same(place.words(for: .removeReport("r1")), [
    python, "-I", "-B", place.code + "/repos/repo_history.py", "remove", "r1",
  ])
  same(place.words(for: .updatePrepare("1.2.0")), [
    python, "-I", "-B", place.code + "/repos/update_install.py", "prepare", "1.2.0",
  ])
  same(place.words(for: .updateFinish("1.2.0")), [
    python, "-I", "-B", place.code + "/repos/update_install.py", "finish", "1.2.0",
  ])
  same(place.words(for: .setClonePrompt(true)), [
    python, "-I", "-B", place.code + "/repos/clone_guard.py", "enable",
  ])
  same(place.words(for: .setClonePrompt(false)), [
    python, "-I", "-B", place.code + "/repos/clone_guard.py", "disable",
  ])
  same(place.words(for: .addOwner("github.com", "alguien")), [
    python, "-I", "-B", place.code + "/repos/clone_guard.py", "trust", "github.com", "alguien",
  ])
  same(place.words(for: .removeOwner("github.com", "alguien")), [
    python, "-I", "-B", place.code + "/repos/clone_guard.py", "untrust", "github.com", "alguien",
  ])
  same(place.words(for: .setAgent("claude", true)), [
    python, "-I", "-B", place.code + "/repos/clone_guard.py", "agent-enable", "claude",
  ])
  same(place.words(for: .setAgent("claude", false)), [
    python, "-I", "-B", place.code + "/repos/clone_guard.py", "agent-disable", "claude",
  ])
  same(problem(.prepareSandbox, Outcome(code: 1, output: "", error: "x")), "No se pudo preparar la imagen del sandbox. Comprueba que el motor funcione.")
  same(problem(.analyzeRepo("github.com/a/b", false, false), Outcome(code: 3, output: "", error: "No hay un motor.")), "No hay un motor.")
  same(problem(.analyzeRepo("github.com/a/b", false, false), Outcome(code: 2, output: "{}", error: "")), nil)
  same(problem(.cloneRepo(address: "https://github.com/a/b", branch: "main", commit: "abc", parent: "/tmp"),
               Outcome(code: 1, output: "{\"ok\": false}", error: "")), "No se pudo clonar el repositorio.")
  same(problem(.removeReport("r1"), Outcome(code: 1, output: "", error: "")), "No se pudo quitar el análisis.")
  same(problem(.updatePrepare("1.2.0"), Outcome(code: 1, output: "{\"ok\":false}", error: "")), nil)
  same(problem(.updateFinish("1.2.0"), Outcome(code: 1, output: "{\"ok\":false}", error: "")), nil)
  same(problem(.setSandboxEngine("colima"), Outcome(code: 2, output: "", error: "")), "No se pudo cambiar el motor del sandbox.")
}

func testUpdateInstall() {
  same(parseUpdateStep(Outcome(code: 0, output: "{\"ok\":true,\"stage\":\"/tmp/stage\"}", error: "")),
       UpdateStep(ok: true, message: "", stage: "/tmp/stage"))
  same(parseUpdateStep(Outcome(code: 1, output: "{\"ok\":false,\"message\":\"sin red\"}", error: "")),
       UpdateStep(ok: false, message: "sin red", stage: ""))
  same(parseUpdateStep(Outcome(code: 0, output: "no es json", error: "")), nil)
  same(parseUpdateStep(Outcome(code: 0, output: "{\"ok\":true,\"stage\":\"relativo\"}", error: "")), nil)
  same(parseUpdateStep(Outcome(code: 0, output: "{\"ok\":true,\"stage\":\"/tmp/a\\u0000b\"}", error: "")), nil)

  let stage = "/tmp/una carpeta/stage"
  let script = adminScript(.update(stage: stage), [])!
  same(script.utf8.allSatisfy { $0 < 128 }, true, script)
  same(script.contains("install-root.zsh"), true)
  same(script.contains("with administrator privileges"), true)
  same(changeResult(ScriptAnswer(text: "No se instaló nada: falta algo.\n1"), .update(stage: stage)),
       .failed("No se instaló nada: falta algo."))
  same(changeResult(ScriptAnswer(errorNumber: -128), .update(stage: stage)), .cancelled)
  same(changeResult(ScriptAnswer(text: "\n0"), .update(stage: stage)), .done)

}

// --- Las listas de dominios ---

/// lists-check.json, de check-update.zsh: cuándo se buscaron listas nuevas y cuáles hay.
func testListsCheck() {
  let raw = json([
    "checked": iso(), "commit": String(repeating: "a", count: 40), "error": NSNull(),
    "available": ["otra.txt": ["sha256": "x"], "rdap.txt": ["sha256": "y"], "known.txt": "no es un objeto"],
  ])
  let found = parseListsCheck(.data(raw))
  same(found.checked, parseTime(iso()))
  same(found.available, ["rdap.txt"], "solo las cinco, en su orden, y con lo que tiene los datos que usa la app")
  same(found.error, nil)
  same(parseListsCheck(.missing), ListsCheck(), "sin la búsqueda no se sabe nada")
  same(parseListsCheck(.data(Data("{".utf8))), ListsCheck())
  same(parseListsCheck(.unreadable), ListsCheck())
  same(parseListsCheck(.data(json(["checked": "ayer"]))).checked, nil, "una hora que no se entiende no vale")
  same(parseListsCheck(.data(json(["error": "  "]))).error, nil)
  same(
    parseListsCheck(.data(json(["error": "No se pudo leer el manifiesto de listas del repositorio.\u{1b}[2J"]))).error,
    "No se pudo leer el manifiesto de listas del repositorio.?[2J")
  same(parseListsCheck(.data(json(["available": ["known.txt": ["sha256": "x"], "suffixes.txt": ["sha256": "y"]]]))).available,
       ["known.txt", "suffixes.txt"])
  let sha = String(repeating: "a", count: 64)
  let pending = parseListsCheck(.data(json([
    "checked": iso(),
    "available": ["known.txt": ["sha256": sha], "rdap.txt": ["sha256": "no-es-una-huella"]],
  ])))
  same(pending.available, ["known.txt", "rdap.txt"])
  same(pending.shas, ["known.txt": sha], "solo la huella que sirve")
}

/// Lo que imprime `lists_info.py info`: las cinco listas, lo que se sabe de las nuevas y los scripts permitidos.
func testListsInfo() {
  let entries: [[String: Any]] = [
    [
      "name": "known.txt", "label": "Dominios de malware", "description": "Los de quien publicó malware en npm.",
      "count": 162, "date": "2026-12-29", "version": NSNull(), "updated": "2026-12-29T10:15:00-03:00",
      "source": "Reportes de OSV", "sha256": String(repeating: "c", count: 64),
      "appliedSha256": String(repeating: "d", count: 64),
    ],
    [
      "name": "suffixes.txt", "label": "Terminaciones públicas", "description": "Bajo las que cualquiera registra.",
      "count": 0, "date": "2026-12-28", "version": "2026-12-23_14-22-00_UTC", "updated": NSNull(),
      "source": "Public Suffix List",
    ],
    ["name": "otra.txt", "label": "x", "description": "x", "count": 1, "date": "ayer", "source": ""],
  ]
  let answer: [String: Any] = [
    "updated": "2026-12-29T10:15:00-03:00", "checked": "2026-12-29T11:00:00-03:00",
    "available": ["suffixes.txt", "otra.txt"], "lists": entries, "allowed": ["sharp@1.2.3", " vite "],
    "allowedError": NSNull(),
  ]
  let info = parseListsInfo(json(answer))
  same(info?.updated, parseTime("2026-12-29T10:15:00-03:00"))
  same(info?.checked, parseTime("2026-12-29T11:00:00-03:00"))
  same(info?.available, ["suffixes.txt"], "las que no son de las cinco no se muestran")
  same(info?.allowed, ["sharp@1.2.3", "vite"])
  same(info?.allowedError, nil)
  same(info?.lists.map(\.name), ["known.txt", "suffixes.txt"])
  let known = info?.lists.first, suffixes = info?.lists.last
  same(known?.label, "Dominios de malware")
  same(known?.detail, "Los de quien publicó malware en npm.")
  same(known?.source, "Reportes de OSV")
  same(known?.count, 162)
  same(known?.date, parseDay("2026-12-29"))
  same(known?.version, nil)
  same(known?.updated, parseTime("2026-12-29T10:15:00-03:00"))
  same(known?.sha256, String(repeating: "c", count: 64))
  same(known?.appliedSha256, String(repeating: "d", count: 64))
  same(suffixes?.sha256, nil, "sin huella no se inventa")
  same(suffixes?.appliedSha256, nil)
  same(suffixes?.count, nil, "una lista sin entradas que valgan no es una lista de cero entradas")
  same(suffixes?.version, "2026-12-23_14-22-00_UTC")
  same(suffixes?.updated, nil)
  same(suffixes?.date, parseDay("2026-12-28"))

  // Lo que no es lo que imprime lists_info.py no se muestra como si no hubiera listas.
  same(parseListsInfo(Data("no es json".utf8)), nil)
  same(parseListsInfo(json(["allowed": []])), nil)
  same(parseListsInfo(json(["lists": []]))?.lists ?? [], [])
  same(parseListsInfo(json(["lists": entries, "allowed": [3, "vite"]])),
       parseListsInfo(json(["lists": entries, "allowed": ["vite"]])))
  let damaged = parseListsInfo(json(["lists": entries, "allowedError": "No se pudo leer la lista de scripts permitidos.\n"]))
  same(damaged?.allowed ?? [], [])
  same(damaged?.allowedError, "No se pudo leer la lista de scripts permitidos.")
  same(parseListsInfo(json(["lists": entries, "allowedError": ""]))?.allowedError, nil)
  same(parseListsInfo(json(["lists": entries, "updated": "ayer"]))?.updated, nil)
  let badSha = parseListsInfo(json(["lists": [["name": "known.txt", "sha256": "no-es-una-huella"]]]))
  same(badSha?.lists.first?.sha256, nil, "una huella que no es sha256 se deja de lado")

  // El buscador: dónde está, cómo, y qué servidor le toca.
  let search = parseListsSearch(json([
    "query": "malo.com",
    "matches": [
      ["list": "known.txt", "entry": "malo.com", "kind": "exact", "rdap": "https://rdap.verisign.com/com/v1/"],
      ["list": "suffixes.txt", "entry": "com", "kind": "covered", "rdap": NSNull()],
      ["list": "rdap.txt", "entry": "com https://rdap.verisign.com/com/v1/", "kind": "server",
       "rdap": "https://rdap.verisign.com/com/v1/"],
      ["list": "otra.txt", "entry": "x", "kind": "exact", "rdap": NSNull()],
      ["list": "known.txt", "entry": "y", "kind": "otra", "rdap": NSNull()],
      ["list": "known.txt", "entry": "z", "kind": "exact", "rdap": "http://no.es.https/"],
    ],
  ]))
  same(search?.query, "malo.com")
  same(search?.matches, [
    ListsMatch(list: "known.txt", entry: "malo.com", kind: .exact, rdap: "https://rdap.verisign.com/com/v1/"),
    ListsMatch(list: "suffixes.txt", entry: "com", kind: .covered, rdap: nil),
    ListsMatch(list: "rdap.txt", entry: "com https://rdap.verisign.com/com/v1/", kind: .server,
               rdap: "https://rdap.verisign.com/com/v1/"),
    ListsMatch(list: "known.txt", entry: "z", kind: .exact, rdap: nil),
  ])
  same(parseListsSearch(Data("no es json".utf8)), nil)
  same(parseListsSearch(json(["query": "x"]))?.matches, nil)
  same(parseListsSearch(json(["query": "x", "matches": []]))?.matches ?? [], [])
}

/// Las fechas de las listas: un día sin hora, como «2026-12-29».
func testListsDates() {
  var calendar = Calendar(identifier: .gregorian)
  calendar.timeZone = .current
  func day(_ text: String) -> [Int]? {
    parseDay(text).map { date in
      let parts = calendar.dateComponents([.year, .month, .day], from: date)
      return [parts.year ?? 0, parts.month ?? 0, parts.day ?? 0]
    }
  }
  same(day("2026-12-29"), [2026, 12, 29])
  same(day("2024-02-29"), [2024, 2, 29], "un año bisiesto")
  for bad in ["", "ayer", "2026-02-30", "2026-13-01", "2026-2-9", "29-12-2026", "2026-12-29T10:00:00-03:00",
              "2026-12-29 ", " 2026-12-29", "2026/12/29", "2026-12-29\n", "x026-12-29", "2026-12-٣١", "2026-12-29."] {
    same(parseDay(bad), nil, bad)
  }
}

/// La fila «Listas de dominios» de «Estado»: al día, con listas nuevas, o sin saber.
func testListsRow() {
  func row(_ lists: ListsCheck?, _ found: GuardStatus? = status(), _ check: CheckState = .idle) -> [String] {
    let rows = protections(found, open: OpenList(), check: check, list: nil, wait: Wait(), now: now, lists: lists)
    return rows.last.map { [$0.name, $0.label, $0.detail] } ?? []
  }
  func last(_ lists: ListsCheck?, _ found: GuardStatus? = status()) -> ProtectionRow? {
    protections(found, open: OpenList(), check: .idle, list: nil, wait: Wait(), now: now, lists: lists).last
  }
  same(last(nil)?.kind, .lists)
  let when = "La última búsqueda fue hace 2 h."
  let good = ListsCheck(checked: now.addingTimeInterval(-7200), available: [], error: nil)
  same(row(good), ["Listas de dominios", "✓ Al día", "\(when) No hay listas nuevas."])
  same(last(good)?.state, .good)
  same(last(good)?.shown.word, "Al día", "el ✓ se dibuja aparte")
  same(last(good)?.button, .showLists)
  same(NSImage(systemSymbolName: Protection.behind.symbol, accessibilityDescription: nil) == nil, false)

  let one = ListsCheck(checked: now.addingTimeInterval(-7200), available: ["known.txt"], error: nil)
  same(row(one), ["Listas de dominios", "Hay listas nuevas", "Cambian known.txt. \(when)"])
  same(last(one)?.state, .behind)
  same(last(one)?.shown.word, "Hay listas nuevas")
  let many = ListsCheck(checked: now.addingTimeInterval(-7200), available: listNames, error: nil)
  same(row(many), ["Listas de dominios", "Hay listas nuevas", "Cambian known.txt, pass_through.txt y 3 más. \(when)"])
  // Casi dos días todavía sirve; dos días o más ya no se sabe.
  let day = 86400.0
  same(row(ListsCheck(checked: now.addingTimeInterval(-(2 * day - 1)), available: [], error: nil)).last,
       "La última búsqueda fue hace 1 día. No hay listas nuevas.")
  let old = ["Listas de dominios", "No se sabe",
             "La última búsqueda fue hace 2 días. Si sigue así, mira el registro."]
  same(row(ListsCheck(checked: now.addingTimeInterval(-2 * day), available: [], error: nil)), old)
  same(row(ListsCheck(checked: now.addingTimeInterval(-3 * day), available: ["known.txt"], error: nil)),
       ["Listas de dominios", "No se sabe",
        "La última búsqueda fue hace 3 días. Si sigue así, mira el registro."],
       "una búsqueda vieja tampoco dice que hay listas nuevas")
  same(last(ListsCheck(checked: now.addingTimeInterval(-3 * day), available: [], error: nil))?.state, .unknown)

  // Sin una búsqueda, o si falló, no se sabe.
  same(row(nil), ["Listas de dominios", "No se sabe", "Todavía no se buscaron listas nuevas."])
  same(row(ListsCheck()), ["Listas de dominios", "No se sabe", "Todavía no se buscaron listas nuevas."])
  let reason = "No se pudo leer el manifiesto de listas del repositorio."
  let failed = ["Listas de dominios", "No se sabe", "No se pudo buscar si hay listas nuevas: «\(reason)»."]
  same(row(ListsCheck(checked: nil, available: [], error: reason)), failed)
  same(last(ListsCheck(checked: nil, available: [], error: reason))?.state, .unknown)
  // La búsqueda de las 10 salió bien y la de las 16 falló: lo que se sabía de las 10 no tapa el fallo.
  same(row(ListsCheck(checked: now.addingTimeInterval(-7200), available: [], error: reason)), failed)
  same(row(ListsCheck(checked: now.addingTimeInterval(-7200), available: ["known.txt"], error: reason)), failed)
  same(last(ListsCheck(checked: now.addingTimeInterval(-7200), available: [], error: reason))?.state, .unknown)
  // Una hora futura no demuestra nada: el reloj pudo cambiar.
  let ahead = ListsCheck(checked: now.addingTimeInterval(600), available: ["known.txt"], error: nil)
  same(row(ahead), ["Listas de dominios", "No se sabe", "Todavía no se buscaron listas nuevas."])

  // Sin la vigilancia tampoco: la búsqueda la hace su agente.
  let silent = ["Listas de dominios", "No se sabe", "La vigilancia no está dando datos."]
  same(row(good, nil), silent)
  same(row(good, status(ago: 700)), silent)
  same(row(good, status(), .unanswered(now.addingTimeInterval(5))), silent)

  // La fila no sale de los hallazgos: no hay código que la deje en duda.
  same(ProtectionRow.Kind.lists.source?.section, nil)
  same(ProtectionRow.Kind.lists.unseen(in: openList(warning(1, "hosts_unblocked", section: 9))), [])

  // Después de aplicar la lista, lists-check.json puede seguir nombrándola, con la misma huella que la que vale: no está
  // pendiente, igual que en lists_info.py.
  let current = String(repeating: "a", count: 64), other = String(repeating: "b", count: 64)
  func info(_ name: String, sha: String?, applied: String? = nil) -> ListsInfo {
    ListsInfo(
      updated: nil, checked: nil, available: [],
      lists: [ListInfo(
        name: name, label: name, detail: "", count: 1, date: nil, version: nil, updated: nil, source: "",
        sha256: sha, appliedSha256: applied)],
      allowed: [], allowedError: nil)
  }
  let check = ListsCheck(checked: now.addingTimeInterval(-7200), available: ["known.txt"], error: nil,
                         shas: ["known.txt": current])
  same(reconcileLists(check, info("known.txt", sha: current)).available, [],
       "una lista con la huella que vale ya no está pendiente")
  same(reconcileLists(check, info("known.txt", sha: other)).available, ["known.txt"], "si la que vale es otra")
  same(reconcileLists(check, info("known.txt", sha: other, applied: current)).available, [],
       "también cuenta la que dice etc/lists.json que se aplicó")
  same(reconcileLists(check, nil).available, ["known.txt"], "sin las listas leídas vale lists-check.json")
  same(reconcileLists(check, info("known.txt", sha: nil)).available, ["known.txt"], "sin huella no se descarta")
  same(reconcileLists(
    ListsCheck(checked: check.checked, available: ["known.txt"], error: nil), info("known.txt", sha: current)).available,
    ["known.txt"], "sin la huella de la pendiente no se descarta")
  same(row(reconcileLists(check, info("known.txt", sha: current))), row(good),
       "la fila de Estado queda ✓ Al día como las listas")
}

/// Los pedidos nuevos, por la ruta del Python instalado y con argumentos. Y la contraseña, con apply-lists.zsh.
func testListsOrders() {
  let place = Place(testRoot: folder), python = place.python
  func lib(_ program: String) -> [String] { [python, "-I", "-B", place.code + "/lib/" + program] }
  let npmGuard = [python, "-I", "-B", place.code + "/npm-guard/npm-guard.py", "npm"]
  same(place.words(for: .listsInfo), lib("lists_info.py") + ["info", "--data", place.data])
  same(place.words(for: .listsSearch("  Malo.com ")), lib("lists_info.py") + ["search", "  Malo.com "])
  same(place.words(for: .allowScriptsAdd("sharp@1.2.3")), npmGuard + ["--permit", "sharp@1.2.3"])
  same(place.words(for: .allowScriptsRemove("sharp@1.2.3")), npmGuard + ["--unpermit", "sharp@1.2.3"])
  same(place.words(for: .listsPrepare("known.txt")), lib("list_update.py") + ["prepare", "known.txt"])
  same(place.words(for: .listsPrepare("")), lib("list_update.py") + ["prepare"])
  same(place.words(for: .listsApply("/tmp/una carpeta")),
       ["/bin/zsh", "-f", place.code + "/apply-lists.zsh", "/tmp/una carpeta"])

  // Primero se pide el permiso a macOS, sin hacer nada; después se aplica, mientras la Mac lo recuerda unos minutos.
  let authorize = adminScript(.authorize, [])!
  same(authorize.utf8.allSatisfy { $0 < 128 }, true, authorize)
  same(
    authorize,
    #"do shell script "/usr/bin/true 2>&1; printf '\\n%s' $?" with administrator privileges without altering line endings"#)
  same(changeResult(ScriptAnswer(text: "\n0"), .authorize), .done)
  same(changeResult(ScriptAnswer(errorNumber: -128), .authorize), .cancelled)
  same(changeResult(ScriptAnswer(text: "\n1"), .authorize),
       .failed("No se pidió el permiso de administrador. Vuelve a intentarlo."))

  // El cuadro de contraseña corre el de la carpeta instalada, con la carpeta que preparó list_update.py.
  let script = adminScript(.lists(stage: "/tmp/una carpeta/stage"), [])!
  same(script.utf8.allSatisfy { $0 < 128 }, true, script)
  same(
    script,
    #"do shell script "/bin/zsh -f '/Library/Application Support/MacCodeGuard/apply-lists.zsh' "#
      + #"$'/tmp/una\\040carpeta/stage' 2>&1; printf '\\n%s' $?" with administrator privileges without altering line endings"#)
  same(adminScript(.lists(stage: "/tmp/a\0b"), []), nil)
  let program = AdminProgram.lists(stage: "/tmp/x")
  same(changeResult(ScriptAnswer(text: "Se aplicaron las listas nuevas: known.txt.\n0"), program), .done)
  same(changeResult(ScriptAnswer(text: "No se cambió nada.\n1"), program), .failed("No se cambió nada."))
  same(changeResult(ScriptAnswer(text: "\n3"), program),
       .failed("No se aplicaron las listas. Vuelve a intentarlo."), "si no dijo por qué")
  same(changeResult(ScriptAnswer(errorNumber: -128), program), .cancelled)

  // Lo que se le dice a la persona cuando no se pudo.
  same(problem(.listsInfo, Outcome(code: 2, output: "", error: "Uso: lists_info.py")),
       "No se pudieron leer las listas. Vuelve a instalar mac-code-guard.")
  same(problem(.listsSearch("x"), Outcome(code: 2, output: "", error: "")),
       "No se pudo buscar en las listas. Vuelve a intentarlo.")
  same(problem(.listsInfo, Outcome(code: 0, output: "{}", error: "")), nil)
  same(problem(.listsSearch("x"), Outcome(code: 0, output: "{}", error: "")), nil)
  let said = "npm-guard: no se pudo leer qué paquetes tienes permitidos, así que la lista no cambió.\n"
  same(problem(.allowScriptsAdd("sharp"), Outcome(code: 1, output: said, error: "")),
       "no se pudo leer qué paquetes tienes permitidos, así que la lista no cambió.")
  same(problem(.allowScriptsRemove("sharp"), Outcome(code: 1, output: "", error: "")),
       "No se cambió la lista de scripts permitidos.")
  same(problem(.allowScriptsAdd("sharp"), Outcome(code: 0, output: said, error: "")), nil)
  same(problem(.listsPrepare("known.txt"), Outcome(code: 1, output: "{\"ok\":false,\"message\":\"sin red\"}", error: "")), nil,
       "prepare dice por qué en su JSON")
  same(problem(.listsApply("/tmp/x"), Outcome(code: 3, output: "No se pudo guardar. Todo quedó como estaba.\n", error: "")),
       "No se pudo guardar. Todo quedó como estaba.")
  same(problem(.listsApply("/tmp/x"), Outcome(code: 1, output: "", error: "")), "No se aplicaron las listas.")
}

/// lists_info.py y npm-guard.py de verdad, en la carpeta instalada de la Mac simulada.
func testListsReal() {
  let place = Place(testRoot: folder)
  func order(_ order: Order) -> Outcome { run(place.words(for: order), environment: place.environment) }
  let npmrc = place.home + "/.npmrc"
  try! Data("allow-scripts=sharp@1.2.3\n".utf8).write(to: URL(fileURLWithPath: npmrc))

  let answer = order(.listsInfo)
  same(answer.code, 0, answer.error)
  let info = parseListsInfo(Data(answer.output.utf8))
  same(info?.lists.map(\.name), listNames)
  same(info?.allowed, ["sharp@1.2.3"])
  same(info?.allowedError, nil)
  same([info?.updated, info?.checked], [nil, nil])
  same(info?.available, [])
  same(info?.lists.allSatisfy { !($0.label.isEmpty) && !($0.detail.isEmpty) && ($0.count ?? 0) > 0 && $0.date != nil }, true)
  same(Set(info?.lists.map(\.source) ?? []), Set(["Reportes de OSV", "Escrita a mano", "Public Suffix List", "IANA"]))
  same(info?.lists.first?.updated, nil, "sin etc/lists.json no se aplicó ninguna")
  same(info?.lists[2].version, "2026-12-23_14-22-00_UTC", "la versión de la Public Suffix List")

  // Un dominio que está en known.txt, un subdominio suyo y su terminación.
  func text(_ name: String) -> String {
    String(decoding: readContents(place.code + "/repos/data/\(name)", limit: 1 << 20).data ?? Data(), as: UTF8.self)
  }
  let domain = text("known.txt").split(separator: "\n").first { !$0.hasPrefix("#") }.map(String.init) ?? ""
  same(domain.isEmpty, false)
  let ending = domain.split(separator: ".").last.map(String.init) ?? ""
  let server = text("rdap.txt").split(separator: "\n").first { $0.hasPrefix("\(ending) ") }
    .flatMap { $0.split(separator: " ").last.map(String.init) } ?? ""
  same(server.hasPrefix("https://"), true, "la terminación \(ending) tiene servidor en rdap.txt")
  let exact = parseListsSearch(Data(order(.listsSearch("  \(domain.uppercased()) ")).output.utf8))
  same(exact?.query, domain)
  same(exact?.matches.first { $0.list == "known.txt" },
       ListsMatch(list: "known.txt", entry: domain, kind: .exact, rdap: server))
  let covered = parseListsSearch(Data(order(.listsSearch("sub." + domain)).output.utf8))
  same(covered?.matches.first { $0.list == "known.txt" }, 
       ListsMatch(list: "known.txt", entry: domain, kind: .covered, rdap: server))
  same(covered?.matches.first { $0.list == "suffixes.txt" }?.entry, ending)
  same(covered?.matches.first { $0.list == "rdap.txt" }?.kind, .server)
  same(parseListsSearch(Data(order(.listsSearch("no es un dominio..")).output.utf8))?.matches, [])
  same(parseListsSearch(Data(order(.listsSearch("ejemplo.zzz")).output.utf8))?.matches, [])

  // Los scripts permitidos se agregan y se quitan con la misma implementación que `mcg npm-guard permitir`.
  let added = order(.allowScriptsAdd("vite"))
  same(added.code, 0, added.output + added.error)
  same(parseListsInfo(Data(order(.listsInfo).output.utf8))?.allowed, ["sharp@1.2.3", "vite"])
  let removed = order(.allowScriptsRemove("sharp@1.2.3"))
  same(removed.code, 0, removed.output + removed.error)
  same(parseListsInfo(Data(order(.listsInfo).output.utf8))?.allowed, ["vite"])
  let refused = order(.allowScriptsAdd("un nombre"))
  same(refused.code, 1, refused.output)
  same(problem(.allowScriptsAdd("un nombre"), refused)?.isEmpty, false)

  // Un .npmrc que no se entiende: lo dice, y las listas siguen ahí.
  try! Data("allow-scripts=${X}\n".utf8).write(to: URL(fileURLWithPath: npmrc))
  let damaged = parseListsInfo(Data(order(.listsInfo).output.utf8))
  same(damaged?.allowed, [])
  same(damaged?.allowedError?.isEmpty, false)
  same(damaged?.lists.map(\.name), listNames)
}

/// El Monitor lee lists-check.json para la fila de «Estado», y carga las listas sin bloquear la ventana.
func testListsMonitor() {
  let place = Place(testRoot: folder)
  mkdir(place.data, 0o700)
  var time = Date()
  func write(_ name: String, _ value: Any) {
    try! JSONSerialization.data(withJSONObject: value).write(to: URL(fileURLWithPath: place.data + "/" + name))
  }
  func iso(_ date: Date) -> String { date.ISO8601Format().replacingOccurrences(of: "Z", with: "+00:00") }
  write("status.json", [
    "state": "ok", "ts": iso(time), "full_ts": iso(time), "fda": true, "incomplete": false, "unchecked": [Int](),
  ])
  write("lists-check.json", [
    "checked": iso(time), "commit": "", "error": NSNull(), "available": ["known.txt": ["sha256": "x"]],
  ])
  let monitor = Monitor(place: place, clock: { time })
  monitor.start()
  same(wait { monitor.report.rows.last?.label == "Hay listas nuevas" }, true)
  same(monitor.report.rows.last?.detail, "Cambian known.txt. La última búsqueda fue hace un momento.")
  same(monitor.listsCheck.available, ["known.txt"])

  // Se aplicó: sin listas nuevas, y al día.
  write("lists-check.json", ["checked": iso(time), "commit": "", "error": NSNull(), "available": [String: Any]()])
  time.addTimeInterval(1)
  monitor.refresh()
  same(wait { monitor.report.rows.last?.label == "✓ Al día" }, true)

  // lists_info.py, de verdad: las listas y los scripts permitidos.
  try! Data("allow-scripts=vite\n".utf8).write(to: URL(fileURLWithPath: place.home + "/.npmrc"))
  monitor.loadLists()
  same(wait { monitor.lists != nil }, true)
  same(monitor.listsProblem, nil)
  same(monitor.lists?.allowed, ["vite"])
  same(monitor.lists?.lists.map(\.name), listNames)
  same(monitor.lists?.lists.allSatisfy { ($0.sha256 ?? "").count == 64 } ?? false, true)
  // Se aplicó una lista y lists-check.json todavía la nombra, con la misma huella que la que vale: Estado queda al día.
  let current = monitor.lists?.lists.first { $0.name == "known.txt" }?.sha256 ?? ""
  same(current.count, 64)
  write("lists-check.json", [
    "checked": iso(time), "commit": "", "error": NSNull(), "available": ["known.txt": ["sha256": current]],
  ])
  monitor.refresh()
  same(wait { monitor.report.rows.last?.label == "✓ Al día" }, true)
  same(monitor.listsCheck.available, [], "la fila de Estado hace la misma cuenta que las listas")
  write("lists-check.json", [
    "checked": iso(time), "commit": "", "error": NSNull(),
    "available": ["known.txt": ["sha256": String(repeating: "0", count: 64)]],
  ])
  monitor.refresh()
  same(wait { monitor.report.rows.last?.label == "Hay listas nuevas" }, true)
  var searched: ListsSearch?
  monitor.searchLists("vite") { searched = $0 }
  same(wait { searched != nil }, true)
  same(searched?.query, "vite")

  var done = false, why: String? = "sin respuesta"
  monitor.changeAllowed("sharp", add: true) { why = $0; done = true }
  same(wait { done }, true)
  same(why, nil)
  same(monitor.lists?.allowed, ["vite", "sharp"])
  done = false
  monitor.changeAllowed("vite", add: false) { why = $0; done = true }
  same(wait { done }, true)
  same(why, nil)
  same(monitor.lists?.allowed, ["sharp"])

  // Si lists_info.py no está, se dice, y lo que se sabía sigue.
  remove(place.code + "/lib/lists_info.py")
  monitor.loadLists()
  same(wait { monitor.listsProblem != nil }, true)
  same(monitor.lists?.allowed, ["sharp"], "lo último que se sabía")
}

/// La página «Protecciones › Listas»: las filas, el buscador, los estados y las fechas, sin pantalla.
func testListsView() {
  let day = parseDay("2026-12-29")!
  func list(_ name: String, _ label: String, count: Int?, date: Date?, updated: Date? = nil,
            source: String = "") -> ListInfo {
    ListInfo(name: name, label: label, detail: "De \(label).", count: count, date: date, version: nil,
             updated: updated, source: source)
  }
  let labels = [
    "known.txt": "Dominios de malware", "pass_through.txt": "Servicios de paso",
    "suffixes.txt": "Terminaciones públicas", "shared_hosting.txt": "Alojamientos compartidos",
    "rdap.txt": "Servidores RDAP",
  ]
  let five = listNames.map { list($0, labels[$0]!, count: 1, date: day, source: "Sale de \($0)") }
  let info = ListsInfo(
    updated: local(29, 10, 15), checked: local(29, 11), available: ["suffixes.txt"],
    lists: [
      list("known.txt", "Dominios de malware", count: 162, date: day, source: "Reportes de OSV"),
      list("suffixes.txt", "Terminaciones públicas", count: 1, date: day, source: "Public Suffix List"),
      list("rdap.txt", "Servidores RDAP", count: nil, date: nil, source: ""),
    ],
    allowed: ["sharp@1.2.3", "vite"], allowedError: nil)
  same(listsPage(info: nil, problem: nil), .loading, "mientras carga")
  same(listsPage(info: nil, problem: "sin listas"), .failed("sin listas"), "sin nada que mostrar")
  same(listsPage(info: info, problem: nil), .ready(info, warning: nil))
  same(listsPage(info: info, problem: "no se pudo leer"), .ready(info, warning: "no se pudo leer"),
       "con listas ya leídas, el problema va arriba")
  let rows = listsRows(info, isUpdating: false, now: local(29, 12))
  same(rows.map(\.name), ["known.txt", "suffixes.txt", "rdap.txt"])
  same(rows.map(\.count), ["162 entradas", "1 entrada", "No se sabe"])
  same(rows.map(\.date), ["Contenido del 29 dic", "Contenido del 29 dic", "No se sabe"])
  same(rows.map(\.source), ["Reportes de OSV", "Public Suffix List", nil])
  same(rows.map(\.isNew), [false, true, false])
  same(rows.map(\.isReadable), [true, true, false])
  same(rows.map(\.canUpdate), [true, true, true])
  same(listsRows(info, isUpdating: true, now: local(29, 12)).allSatisfy { !$0.canUpdate }, true,
       "mientras se actualiza no se puede pedir otra vez")
  same(listsRows(nil, isUpdating: false, now: local(29, 12)), [])
  same(listRowDetail(rows[1]), "1 entrada · Contenido del 29 dic · Sale de Public Suffix List")
  same(listRowDetail(rows[2]), "No se pudo leer la lista", "no se ve como si no tuviera entradas")
  same(unreadableLists(info), ["pass_through.txt", "shared_hosting.txt", "rdap.txt"])
  same(unreadableListsText(["rdap.txt"]), "No se pudo leer: rdap.txt.")
  same(unreadableListsText(["known.txt", "rdap.txt"]), "No se pudieron leer: known.txt y rdap.txt.")
  let all = ListsInfo(updated: nil, checked: nil, available: [], lists: five, allowed: [], allowedError: nil)
  same(unreadableLists(all), [])
  // lists_info.py siempre manda las cinco: una que llega sin cantidad es ilegible, no vacía.
  let broken = ListsInfo(updated: nil, checked: nil, available: [], lists: five.map {
    $0.name == "suffixes.txt"
      ? list("suffixes.txt", "Terminaciones públicas", count: nil, date: nil, source: "Public Suffix List") : $0
  }, allowed: [], allowedError: nil)
  same(unreadableLists(broken), ["suffixes.txt"])
  same(listRowDetail(listsRows(broken, isUpdating: false, now: local(29, 12))[2]), "No se pudo leer la lista")
  same(listDateText(parseDay("2025-12-29"), now: local(29, 12)), "Contenido del 29 dic 2025",
       "otro año lleva el año, como las demás fechas")

  same(listsUpdatedText(nil, now: local(29, 12)), "Todavía no se actualizó.")
  same(listsUpdatedText(local(29, 10, 15), now: local(29, 12)), "La última actualización fue hoy a las 10:15.")
  same(listsUpdatedText(local(28, 18, 20), now: local(29, 12)), "La última actualización fue ayer a las 18:20.")
  same(listsUpdatedText(local(20, 9), now: local(29, 12)), "La última actualización fue el 20 dic a las 09:00.")
  same(listsCheckedText(nil, now: local(29, 12)), "No se sabe cuándo se buscaron listas nuevas.")
  same(listsCheckedText(local(29, 11), now: local(29, 12)), "La última búsqueda fue hoy a las 11:00.")
  same(listsAvailableText([]), nil)
  same(listsAvailableText(["known.txt"]), "Hay listas nuevas: known.txt.")
  same(listsAvailableText(["known.txt", "rdap.txt", "suffixes.txt"]),
       "Hay listas nuevas: known.txt, rdap.txt y suffixes.txt.")

  // El buscador de dominios.
  let search = ListsSearch(query: "malo.com", matches: [
    ListsMatch(list: "known.txt", entry: "malo.com", kind: .exact, rdap: "https://rdap.verisign.com/com/v1/"),
    ListsMatch(list: "suffixes.txt", entry: "com", kind: .covered, rdap: nil),
    ListsMatch(list: "shared_hosting.txt", entry: "*.com", kind: .covered, rdap: nil),
    ListsMatch(list: "rdap.txt", entry: "com https://rdap.verisign.com/com/v1/", kind: .server,
               rdap: "https://rdap.verisign.com/com/v1/"),
  ])
  let found = searchMatches(search, lists: all.lists)
  same(found.map(\.label), ["Dominios de malware", "Terminaciones públicas", "Alojamientos compartidos", "Servidores RDAP"])
  same(found.map(\.kind), [
    "Coincide con una entrada", "La cubre una terminación pública", "La cubre un alojamiento compartido",
    "Es el servidor RDAP de su terminación",
  ])
  same(found.first?.rdap, "https://rdap.verisign.com/com/v1/")
  same(searchNote(search, matches: found), nil)
  let none = ListsSearch(query: "ejemplo.zzz", matches: [])
  same(searchNote(none, matches: searchMatches(none, lists: all.lists)),
       "«ejemplo.zzz» no está en ninguna de las cinco listas.")
  same(searchNote(ListsSearch(query: "", matches: []), matches: []),
       "Escribe un dominio para buscar en las listas.")

  // Los scripts permitidos: el filtro no distingue mayúsculas ni tildes.
  same(allowedMatches(["sharp", "sharp@1.2.3", "vite", "Ñandú"], query: ""),
       ["sharp", "sharp@1.2.3", "vite", "Ñandú"])
  same(allowedMatches(["sharp", "sharp@1.2.3", "vite", "Ñandú"], query: " SHARP "), ["sharp", "sharp@1.2.3"])
  same(allowedMatches(["sharp", "vite", "Ñandú"], query: "nandu"), ["Ñandú"])
  same(allowedMatches(["sharp"], query: "otro"), [])

  // Después de preparar: aplicar, avisar que no hay nada nuevo o decir el error.
  same(listsNext(UpdateStep(ok: true, message: "Hay listas nuevas: known.txt.", stage: "/tmp/x")),
       .apply(stage: "/tmp/x"))
  same(listsNext(UpdateStep(ok: true, message: "No hay listas nuevas.", stage: "")),
       .done(message: "No hay listas nuevas."))
  same(listsNext(UpdateStep(ok: true, message: "", stage: "")), .done(message: "No hay listas nuevas."))
  same(listsNext(UpdateStep(ok: false, message: "No se pudo bajar known.txt.", stage: "")),
       .failed(message: "No se pudo bajar known.txt."), "un error no pide la contraseña")
  same(listsNext(UpdateStep(ok: false, message: "", stage: "")),
       .failed(message: "No se pudo preparar la actualización de las listas."))
  same(listsApplyProblem(.done), nil)
  same(listsApplyProblem(.cancelled), "No se actualizaron las listas: se canceló la contraseña.")
  same(listsApplyProblem(.failed("No se pudo guardar.")), "No se pudo guardar.")
  same(listsApplyProblem(.partly("Lo demás quedó.")), "Lo demás quedó.")

  // El resumen de lo que cambió, con la fecha nueva.
  let before = ListsInfo(updated: local(20, 9), checked: nil, available: [], lists: [
    list("known.txt", "Dominios de malware", count: 162, date: day, updated: local(20, 9)),
    list("suffixes.txt", "Terminaciones públicas", count: 10, date: day, updated: local(20, 9)),
    list("rdap.txt", "Servidores RDAP", count: nil, date: nil),
  ], allowed: [], allowedError: nil)
  let after = ListsInfo(updated: local(29, 10, 15), checked: nil, available: [], lists: [
    list("known.txt", "Dominios de malware", count: 170, date: day, updated: local(29, 10, 15)),
    list("suffixes.txt", "Terminaciones públicas", count: 8, date: day, updated: local(29, 10, 15)),
    list("rdap.txt", "Servidores RDAP", count: 4, date: day, updated: local(29, 10, 15)),
  ], allowed: [], allowedError: nil)
  same(listsUpdateNote(before: before, after: after, now: local(29, 12)),
       "known.txt: 8 entradas nuevas y suffixes.txt: 2 entradas menos. La última actualización fue hoy a las 10:15.")
  let sameCounts = ListsInfo(updated: local(29, 10, 15), checked: nil, available: [], lists: [
    list("known.txt", "Dominios de malware", count: 162, date: day, updated: local(29, 10, 15)),
  ], allowed: [], allowedError: nil)
  same(listsUpdateNote(before: before, after: sameCounts, now: local(29, 12)),
       "Se actualizaron las listas. La última actualización fue hoy a las 10:15.")
  same(listsUpdateNote(before: nil, after: after, now: local(29, 12)),
       "Se actualizaron las listas. La última actualización fue hoy a las 10:15.",
       "sin lo de antes no inventa cuántas cambiaron")
}

/// Actualizar las listas de verdad, sin red ni contraseña: progreso, cuándo se pide permiso y qué queda al terminar.
func testListsFlow() {
  let monitor = Monitor(place: Place(testRoot: folder))
  func step(_ ok: Bool, _ message: String = "", stage: String = "") -> UpdateStep {
    UpdateStep(ok: ok, message: message, stage: stage)
  }

  var prepared: [String] = []
  var applied: [String] = []
  var reloads = 0
  var answerPrepare: (String) -> UpdateStep = { _ in step(true, "No hay listas nuevas.") }
  let actions = ListsActions(
    monitor, now: { local(29, 12) },
    prepare: { name, then in prepared.append(name); then(answerPrepare(name)) },
    apply: { stage, phase, then in
      applied.append(stage)
      phase(.asking)
      phase(.applying)
      then(.done)
    },
    reload: { then in reloads += 1; then() },
    search: { query, then in then(ListsSearch(query: query, matches: [])) },
    changeAllowed: { _, _, then in then(nil) })

  // Un error al preparar no pide la contraseña ni aplica nada, y conserva lo que decían las fechas.
  answerPrepare = { _ in step(false, "No se pudo bajar known.txt.") }
  actions.update()
  same(prepared, [""], "«Actualizar ahora» pide las cinco")
  same(applied, [], "un error de preparación no llama a aplicar")
  same(actions.isUpdating, false)
  same(actions.progress, nil)
  same(actions.problem, "No se pudo bajar known.txt.")
  same(actions.note, nil)
  same(reloads, 0, "lo que había sigue valiendo")

  // Sin listas nuevas no pide la contraseña.
  answerPrepare = { _ in step(true, "No hay listas nuevas.") }
  actions.update("known.txt")
  same(prepared.last, "known.txt", "«Actualizar» de una fila pide esa lista")
  same(applied, [], "sin cambios no pide contraseña")
  same(actions.problem, nil)
  same(actions.note, "No hay listas nuevas.")
  same(reloads, 1)

  // El avance: preparar, pedir permiso, aplicar, y el resumen al terminar.
  var held: ((UpdateStep) -> Void)?
  var heldApply: ((ChangeResult) -> Void)?
  var applyPhase: ((ListsApplyPhase) -> Void)?
  let live = ListsActions(
    monitor, now: { local(29, 12) },
    prepare: { name, then in prepared.append(name); held = then },
    apply: { stage, phase, then in
      applied.append(stage)
      applyPhase = phase
      heldApply = then
    },
    reload: { then in then() },
    search: { _, then in then(nil) })
  live.update()
  same(live.isUpdating, true)
  same(live.progress, "Preparando listas…")
  same(applied.count, 0)
  held?(step(true, "Hay listas nuevas.", stage: "/tmp/listas"))
  same(live.isUpdating, true)
  same(live.progress, "Pidiendo permiso…")
  same(applied.last, "/tmp/listas")
  applyPhase?(.asking)
  same(live.progress, "Pidiendo permiso…", "mientras macOS pide la contraseña")
  applyPhase?(.applying)
  same(live.progress, "Aplicando listas…", "mientras se aplican las listas")
  heldApply?(.done)
  same(live.isUpdating, false)
  same(live.progress, nil)
  same(live.problem, nil)
  same(live.note, "Se actualizaron las listas.", "dice cómo quedó y con qué fecha")

  // Mientras actualiza no se pide otra vez.
  prepared = []
  live.update()
  live.update()
  live.update("known.txt")
  same(prepared, [""], "una actualización a la vez")
  held?(step(false, "sin red"))
  same(live.problem, "sin red")
  same(live.note, nil)

  // Cancelar la contraseña no cambia nada y dice por qué.
  live.update()
  held?(step(true, "Hay listas nuevas.", stage: "/tmp/listas"))
  heldApply?(.cancelled)
  same(live.isUpdating, false)
  same(live.problem, "No se actualizaron las listas: se canceló la contraseña.")
  same(live.note, nil)
  live.update()
  held?(step(true, "Hay listas nuevas.", stage: "/tmp/listas"))
  heldApply?(.failed("No se pudo guardar. Todo quedó como estaba."))
  same(live.problem, "No se pudo guardar. Todo quedó como estaba.")
  same(live.note, nil)

  // El buscador y los scripts permitidos.
  var queries: [String] = []
  var searchAnswer: ListsSearch? = ListsSearch(query: "malo.com", matches: [])
  var changed: [[String]] = []
  var changeError: String?
  let editing = ListsActions(
    monitor, now: { local(29, 12) },
    prepare: { _, then in then(step(false, "x")) }, apply: { _, _, _ in }, reload: { then in then() },
    search: { query, then in queries.append(query); then(searchAnswer) },
    changeAllowed: { name, add, then in
      changed.append([name, add ? "add" : "remove"])
      then(changeError)
    })
  editing.find("  malo.com ")
  same(queries, ["malo.com"])
  same(editing.found, ListsSearch(query: "malo.com", matches: []))
  same(editing.searchProblem, nil)
  same(editing.isSearching, false)
  editing.find("   ")
  same(queries, ["malo.com"], "no busca en vacío")
  searchAnswer = nil
  editing.find("otro.com")
  same(editing.found, nil)
  same(editing.searchProblem, "No se pudo buscar en las listas")

  editing.addAllowed("  sharp  ")
  same(changed, [["sharp", "add"]])
  same(editing.allowedProblem, nil)
  same(editing.isBusy, false)
  editing.addAllowed("   ")
  same(changed, [["sharp", "add"]], "no agrega en vacío")
  changeError = "No se cambió la lista de scripts permitidos."
  editing.removeAllowed("sharp")
  same(changed.last, ["sharp", "remove"])
  same(editing.allowedProblem, "No se cambió la lista de scripts permitidos.")
  changeError = nil
  editing.removeAllowed("vite")
  same(editing.allowedProblem, nil, "el error de antes no queda pegado")
}

// --- Vigilar tu navegador ---

/// La opción de la tarjeta «Cuida tu navegador»: cómo se lee, cómo se cambia sin contraseña y lo que muestra.
func testBrowserWatch() {
  // Lo que contesta browser_watch.py state: solo «on» lo está.
  same(parseBrowserWatch(Outcome(code: 0, output: "on\n", error: "")), true)
  same(parseBrowserWatch(Outcome(code: 0, output: "off\n", error: "")), false)
  for word in ["on", "off", "ON\n", "On\n", "on\r\n", "on\n\n", " on\n", "on \n", "", "on\nbasura\n", "true\n"] {
    same(parseBrowserWatch(Outcome(code: 0, output: word, error: "")), nil, word)
  }
  same(parseBrowserWatch(Outcome(code: 3, output: "on\n", error: "browser_watch.py: x")), nil)
  same(parseBrowserWatch(Outcome(code: notStarted, output: "", error: "")), nil)

  // La tarjeta: apagada, encendida con el permiso, o encendida esperándolo. Sin saber si el permiso está, lo pide.
  same(browserWatchCard(browserWatch: false, fda: nil), .off)
  same(browserWatchCard(browserWatch: false, fda: false), .off)
  same(browserWatchCard(browserWatch: false, fda: true), .off)
  same(browserWatchCard(browserWatch: true, fda: true), .on)
  same(browserWatchCard(browserWatch: true, fda: false), .needsPermission)
  same(browserWatchCard(browserWatch: true, fda: nil), .needsPermission)

  // Lo que la tarjeta dice de la opción según cómo esté. Apagada no muestra las filas de los navegadores, ni siquiera
  // viejas: no se lee ninguno. El paso a paso y los botones van solo si falta el permiso.
  let off = browserWatchTexts(.off), on = browserWatchTexts(.on), needs = browserWatchTexts(.needsPermission)
  same(off.note != nil, true)
  inside(off.note ?? "", "no se lee ningún navegador")
  same([off.rows, off.buttons], [false, false])
  same(off.steps, [])
  same(on.note, nil)
  same([on.rows, on.buttons], [true, false])
  same(on.steps, [])
  inside(needs.note ?? "", "Acceso total al disco")
  same([needs.rows, needs.buttons], [false, true])
  same(needs.steps, browserWatchSteps)

  // El paso a paso para dar el permiso, como lo nombra Ajustes del Sistema.
  same(browserWatchSteps.count, 3)
  inside(browserWatchSteps[0], "Ajustes del Sistema", "Privacidad y seguridad", "Acceso total al disco")
  inside(browserWatchSteps[1], "mac-code-guard")
  inside(browserWatchSteps[2], "contraseña")

  // Leer y cambiar la opción es una orden de browser_watch.py, por su ruta completa y sin administrador.
  let place = Place(testRoot: folder)
  let program = [place.python, "-I", "-B", place.code + "/lib/browser_watch.py"]
  same(place.words(for: .browserWatch), program + ["state"])
  same(place.words(for: .setBrowserWatch(true)), program + ["enable"])
  same(place.words(for: .setBrowserWatch(false)), program + ["disable"])
  for order in [Order.browserWatch, .setBrowserWatch(true)] {
    same(place.words(for: order).allSatisfy { !$0.contains("administrator") }, true, "sin contraseña")
  }

  // Lo que se le dice a la persona si no se pudo leer o cambiar.
  same(problem(.browserWatch, Outcome(code: 0, output: "on\n", error: "")), nil)
  same(problem(.setBrowserWatch(true), Outcome(code: 0, output: "", error: "")), nil)
  same(problem(.browserWatch, Outcome(code: 3, output: "", error: "browser_watch.py: x")),
       "No se pudo leer si se vigilan tus navegadores. Vuelve a instalar mac-code-guard.")
  let link = "browser_watch.py: browser-watch: es un enlace o no es un archivo\n"
  same(problem(.setBrowserWatch(true), Outcome(code: 3, output: "", error: link)),
       "No se pudo cambiar la vigilancia de tu navegador: «browser-watch: es un enlace o no es un archivo».")
  same(problem(.setBrowserWatch(false), Outcome(code: 3, output: "", error: "")),
       "No se pudo cambiar la vigilancia de tu navegador.")
  let python = "python3: can't open file '/lugar/browser_watch.py': [Errno 2] No such file or directory\n"
  same(problem(.setBrowserWatch(false), Outcome(code: 2, output: "", error: python)),
       "No se pudo cambiar la vigilancia de tu navegador. Vuelve a instalar mac-code-guard.")

  // Con browser_watch.py de verdad: leer y cambiar la opción en la carpeta de datos de la Mac simulada.
  func runOrder(_ order: Order) -> Outcome { run(place.words(for: order), environment: place.environment) }
  let npmProgram = [place.python, "-I", "-B", place.code + "/lib/npm_guard_state.py"]
  same(place.words(for: .npmGuardState), npmProgram + ["state"])
  same(place.words(for: .setNpmGuard(false)), npmProgram + ["disable"])
  same(place.words(for: .setNpmGuard(true)), npmProgram + ["enable"])
  same(parseNpmGuardState(runOrder(.npmGuardState)), true)
  same(runOrder(.setNpmGuard(false)).code, 0)
  same(parseNpmGuardState(runOrder(.npmGuardState)), false)
  same(runOrder(.setNpmGuard(true)).code, 0)
  same(parseNpmGuardState(Outcome(code: 3, output: "off\n", error: "")), nil)
  same(parseNpmGuardState(Outcome(code: 0, output: "otro\n", error: "")), nil)
  same(parseBrowserWatch(runOrder(.browserWatch)), false, "sin el archivo está apagada")
  same(runOrder(.setBrowserWatch(true)).code, 0)
  same(parseBrowserWatch(runOrder(.browserWatch)), true)
  same(runOrder(.setBrowserWatch(false)).code, 0)
  same(parseBrowserWatch(runOrder(.browserWatch)), false)

  // El Monitor la lee al arrancar y la actualiza al cambiarla, sin tocar el estado ni el ícono.
  let watchFile = place.data + "/browser-watch"
  func write(_ name: String, _ value: Any) {
    try! JSONSerialization.data(withJSONObject: value).write(to: URL(fileURLWithPath: place.data + "/" + name))
  }
  func status(fda: Bool) {
    write("status.json", [
      "state": "ok", "ts": iso(Date()), "full_ts": iso(Date()), "fda": fda, "incomplete": false, "unchecked": [Int](),
    ])
  }
  write("open.json", [String: Any]())
  status(fda: true)
  try! Data("on\n".utf8).write(to: URL(fileURLWithPath: watchFile))
  let monitor = Monitor(place: place)
  monitor.start()
  same(wait { monitor.browserWatch }, true, "se lee al arrancar")
  same(wait { monitor.summary.state == .ok && monitor.fda == true }, true)
  same(monitor.browserWatchProblem, nil)
  same(browserWatchCard(browserWatch: monitor.browserWatch, fda: monitor.fda), .on)

  let before = [monitor.report.state, monitor.summary.state], message = monitor.summary.message
  let note = monitor.browsersNote, rows = monitor.browsers
  var changed: String? = "sin respuesta"
  monitor.setBrowserWatch(false) { changed = $0 }
  same(wait { changed != "sin respuesta" && !monitor.browserWatch }, true, "se actualiza al cambiar")
  same(changed, nil)
  same(try! String(contentsOfFile: watchFile, encoding: .utf8), "off\n")
  same([monitor.report.state, monitor.summary.state], before, "no toca el estado ni el ícono")
  same(monitor.summary.message, message)
  same(monitor.fda, true, "el mismo permiso de status.json")
  // Apagarla no borra lo que la vigilancia sabe de los navegadores: la tarjeta deja de mostrarlo, y nada más.
  same(note != nil, true, "sin browsers.json, la nota dice por qué")
  same(monitor.browsersNote, note, "la nota sigue en la vigilancia")
  same(monitor.browsers, rows, "los navegadores siguen en la vigilancia")

  // Encendida sin el permiso: la tarjeta pide el paso a paso, y el estado sigue igual.
  status(fda: false)
  monitor.refresh()
  same(wait { monitor.fda == false }, true)
  changed = "sin respuesta"
  monitor.setBrowserWatch(true) { changed = $0 }
  same(wait { changed == nil && monitor.browserWatch }, true)
  same(browserWatchCard(browserWatch: monitor.browserWatch, fda: monitor.fda), .needsPermission)
  same(monitor.report.state, before[0], "el estado no cambia por la opción")

  // Sin browser_watch.py, cambiar no se puede: se dice qué hacer, y queda lo último que se sabía.
  let state = monitor.report.state, programFile = place.code + "/lib/browser_watch.py"
  let programText = FileManager.default.contents(atPath: programFile)
  remove(programFile)
  changed = "sin respuesta"
  monitor.setBrowserWatch(false) { changed = $0 }
  same(wait { changed != "sin respuesta" }, true)
  same(changed, "No se pudo cambiar la vigilancia de tu navegador. Vuelve a instalar mac-code-guard.")
  same(monitor.browserWatchProblem, changed)
  same(monitor.browserWatch, true, "lo último que se sabía")
  same(monitor.report.state, state, "no toca el estado")
  try! programText!.write(to: URL(fileURLWithPath: programFile))

  // Una carpeta en lugar del archivo: browser_watch.py dice por qué no se pudo, y la lee como apagada.
  remove(watchFile)
  mkdir(watchFile, 0o700)
  changed = "sin respuesta"
  monitor.setBrowserWatch(false) { changed = $0 }
  same(wait { changed != "sin respuesta" && !monitor.browserWatch }, true)
  inside(changed ?? "", "No se pudo cambiar la vigilancia de tu navegador", "es un enlace o no es un archivo")
  same(monitor.browserWatchProblem, changed)
  same(monitor.report.state, state)

  // Sin browser_watch.py, leer la opción dice qué falta y no borra lo que se sabía.
  rmdir(watchFile)
  remove(programFile)
  let lastKnown = monitor.browserWatch
  var readProblem: String? = "sin respuesta"
  monitor.loadBrowserWatch { readProblem = $0 }
  same(wait { readProblem != "sin respuesta" }, true)
  same(readProblem, "No se pudo leer si se vigilan tus navegadores. Vuelve a instalar mac-code-guard.")
  same(monitor.browserWatchProblem, readProblem)
  same(monitor.browserWatch, lastKnown, "lo último que se sabía")
}

let groups = [
  "log": testLog, "hostile": testHostileText, "filters": testFilters, "search": testSearch, "icon": testIconState,
  "cleared": testClearedLogKeepsAlert, "reading": testReading, "open": testOpenList, "summary": testSummary,
  "dates": testDatesAndNames, "check": testCheckNow, "notify": testNotify, "announcer": testAnnouncer,
  "version": testNewVersion, "menu": testMenu, "place": testPlace, "environment": testEnvironment, "run": testRun,
  "orders": testOrders, "problems": testProblems, "script": testAdminScript, "watchlist": testWatchList,
  "listorders": testListOrders, "hiddenicon": testHiddenIcon, "advice": testAdvice, "choice": testChoice,
  "times": testTimes, "blocked": testBlockedNotices, "hiddenalert": testHiddenAlert, "monitor": testMonitor, "requests": testRequests,
  "ended": testEndedAlert, "protections": testProtections, "protectiontexts": testProtectionTexts,
  "combinations": testCombinations, "codes": testCodes, "overview": testOverview, "build": testBuild,
  "unchecked": testUnchecked, "checkagain": testCheckAgain, "tablenote": testTableNote, "drawings": testDrawings,
  "report": testReport, "clicks": testClicks, "areas": testAreas, "settings": testSettings,
  "protectionnames": testProtectionNames,
  "statewords": testStateWords, "texts": testRecommendationTexts, "firewall": testFirewall,
  "slowfirewall": testFirewallThatDoesNotAnswer, "unseennames": testUnseenNames, "unseenparts": testUnseenParts,
  "rows": testRows, "rowsapart": testRowsApart, "cutlog": testCutLog, "roworder": testRowOrder, "manyrows": testManyRows,
  "lengths": testLengths, "secondline": testSecondLine, "story": testStory, "wholestory": testWholeStory,
  "waitingrows": testWaitingRows, "visiblerows": testVisibleRows, "wait": testWait, "waitchange": testWaitChange,
  "seenwait": testSeenWait,
  "projectrows": testProjectRows, "projects": testProjects, "reallist": testRealListBehind, "realstories": testRealStories,
  "reminder": testReminder, "afterfirewall": testReminderAfterFirewall, "wrongdates": testWrongReminderDates,
  "browserstates": testBrowserStates, "browserthings": testBrowserThings, "browsersdiffer": testBrowserFilesThatDiffer,
  "browserdoubts": testBrowserDoubts, "browsersfile": testBrowsersFile, "browsernotes": testBrowserNotes,
  "marks": testSectionMarks, "pending": testPendingRecommendations, "realbrowsers": testRealBrowsers,
  "browserowners": testBrowserOwners,
  "sharednames": testSharedNames, "lyingbrowsers": testLyingBrowsers, "browsersreadlate": testBrowsersReadLate,
  "repositories": testRepositories, "updateinstall": testUpdateInstall,
  "listscheck": testListsCheck, "listsinfo": testListsInfo, "listsdates": testListsDates, "listsrow": testListsRow,
  "listsorders": testListsOrders, "listsreal": testListsReal, "listsmonitor": testListsMonitor,
  "listsview": testListsView, "listsflow": testListsFlow, "browserwatch": testBrowserWatch,
]

guard CommandLine.arguments.count > 1, let group = groups[CommandLine.arguments[1]] else {
  print(groups.keys.sorted().joined(separator: "\n"))
  exit(2)
}
group()
