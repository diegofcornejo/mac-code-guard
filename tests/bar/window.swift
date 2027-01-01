// Pruebas de la ventana de verdad (MainWindow.swift), con una Mac simulada. No sale nunca en la pantalla: se pide con
// `prepare`, que la deja lista sin mostrarla.
//
// tests/test_bar.zsh la compila con todo app/bar/, menos main.swift, y corre cada grupo por separado:
//
//   window-tests GRUPO [CARPETA]   CARPETA es una Mac simulada con mac-code-guard «instalado»

import AppKit
import SwiftUI

setvbuf(stdout, nil, _IONBF, 0)  // si una falla, lo que dijo antes no se pierde
NSApplication.shared.setActivationPolicy(.prohibited)

let folder = CommandLine.arguments.count > 2 ? CommandLine.arguments[2] : ""

func check(_ isTrue: Bool, _ what: @autoclosure () -> String, line: UInt = #line) {
  if !isTrue { print("línea \(line): \(what())") }
  precondition(isTrue, line: line)
}

/// Deja trabajar a la ventana hasta que pase, y dice si pasó. El límite solo se gasta si algo falla.
func wait(_ limit: Double = 20, until done: () -> Bool) -> Bool {
  let end = Date().addingTimeInterval(limit)
  while !done() && Date() < end { RunLoop.main.run(until: Date().addingTimeInterval(0.02)) }
  return done()
}

func walk(_ view: NSView) -> [NSView] { [view] + view.subviews.flatMap(walk) }

/// Una ventana con sus datos.
final class Stage {
  let monitor: Monitor
  private let main: MainWindow
  private let place = Place(testRoot: folder)
  private var late = 0.0  // segundos que se adelanta el reloj
  private var readings = 0
  private(set) var window = NSWindow()
  private var count = 0

  init(events: Int = 0, reminder: SavedReminder = SavedReminder(Reminder(next: nil, isOff: false)) { _ in }) {
    var clock = { Date() }
    monitor = Monitor(place: place) { clock() }
    main = MainWindow(monitor, Notifier(), IconSwitch(isOn: true), reminder) { _, _ in }
    clock = { [unowned self] in Date().addingTimeInterval(late) }
    try! FileManager.default.createDirectory(
      atPath: place.data, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
    try? FileManager.default.removeItem(atPath: place.data + "/events.jsonl")
    write("open.json", [String: Any]())
    // La opción de vigilar el navegador empieza encendida, como en una Mac que ya tenía el permiso al actualizar.
    try! Data("on\n".utf8).write(to: URL(fileURLWithPath: place.data + "/browser-watch"))
    review(fullAgo: 60)  // antes de cualquier cosa que pida la prueba
    add(events)
    monitor.onRead = { [unowned self] _ in
      readings += 1
      main.update()
    }
    monitor.start()
    read()
  }

  // --- Los datos ---

  private func write(_ name: String, _ value: Any) {
    try! JSONSerialization.data(withJSONObject: value).write(to: URL(fileURLWithPath: place.data + "/" + name))
  }

  func iso(_ date: Date) -> String { date.ISO8601Format().replacingOccurrences(of: "Z", with: "+00:00") }

  /// La vigilancia acaba de revisar. `fullAgo`: hace cuántos segundos terminó una revisión completa. nil: ninguna.
  /// `fda`: si tiene el Acceso total al disco.
  func review(_ state: String = "ok", incomplete: Bool = false, fullAgo: Double? = 0, fda: Bool = true) {
    let now = Date().addingTimeInterval(late)
    write("status.json", [
      "state": state, "ts": iso(now), "full_ts": fullAgo.map { iso(now.addingTimeInterval(-$0)) } ?? NSNull(), "fda": fda,
      "incomplete": incomplete, "unchecked": [Int](),
    ] as [String: Any])
  }

  /// La persona pide una revisión, y no termina.
  func askInVain() {
    var problem: String??
    monitor.checkNow { problem = $0 }
    check(wait { problem != nil } && problem == .some(nil), "no se pidió la revisión: \(problem as Any)")
    late += 90
    review(incomplete: true, fullAgo: 300)
    read()
    check(monitor.advice?.kind == .slow, "sin el consejo: \(monitor.check)")
  }

  /// Pasa más tiempo del que aguanta sin revisar.
  func stop() { late += staleAfter + 60 }

  private func event(_ number: Int, _ changes: [String: Any] = [:]) -> [String: Any] {
    let event: [String: Any] = [
      "id": "e\(number)", "ts": iso(Date(timeIntervalSince1970: 1_700_000_000 + Double(number) * 60)),
      "level": "aviso", "section": 6, "title": "Algo número \(number)", "detail": "Detalle \(number)",
      "action": "averigua de dónde salió.", "state": "resolved",
    ]
    return event.merging(changes) { $1 }
  }

  /// La clave de lo que sigue abierto.
  static let key = String(repeating: "a", count: 16)

  /// open.json quedó dañado.
  func breakOpen() { try! Data("{".utf8).write(to: URL(fileURLWithPath: place.data + "/open.json")) }

  /// Ese evento del registro sigue abierto. `changes` reemplaza campos.
  func keepOpen(_ number: Int, reviewed: Bool, _ changes: [String: Any] = [:]) {
    let entry = event(number, [
      "state": "open", "key": Stage.key, "code": "x", "digest": Stage.key, "reviewed": reviewed,
    ])
    write("open.json", [Stage.key: entry.merging(changes) { $1 }])
  }

  /// La revisión acaba de terminar y vio esos navegadores: el nombre, y si tiene encendido el modo desarrollador en
  /// «Perfil 1». nil: todavía no hay browsers.json.
  func see(_ browsers: [(String, Bool)]?, uncovered: [String] = []) {
    guard let browsers else { return try! FileManager.default.removeItem(atPath: place.data + "/browsers.json") }
    let found: [[String: Any]] = browsers.map { name, isOn in
      let finding = ["key": Stage.key, "code": "developer_mode", "profile": "Perfil 1"]
      return ["name": name, "profiles": 2, "extensions": 14, "complete": true, "findings": isOn ? [finding] : []]
    }
    write("browsers.json", [
      "at": Int(Date().addingTimeInterval(late).timeIntervalSince1970), "browsers": found, "uncovered": uncovered,
    ] as [String: Any])
  }

  /// Eventos más nuevos que los que hay: «e0» es el más viejo. `changes` reemplaza campos.
  func add(_ more: Int, _ changes: [String: Any] = [:]) {
    let path = place.data + "/events.jsonl"
    var data = FileManager.default.contents(atPath: path) ?? Data()
    for number in count..<(count + more) {
      data += try! JSONSerialization.data(withJSONObject: event(number, changes)) + Data("\n".utf8)
    }
    try! data.write(to: URL(fileURLWithPath: path))
    count += more
  }

  /// Espera una lectura que empezó después de este momento, y que la tabla la muestre.
  func read(line: UInt = #line) {
    for _ in 1...2 {
      let before = readings
      monitor.refresh()
      check(wait { readings > before }, "no se leyó", line: line)
    }
    if monitor.showsLog { check(wait { table?.numberOfRows == monitor.rows.count }, "faltan filas", line: line) }
  }

  // --- La ventana ---

  func open(_ section: Section, _ event: String? = nil) { open(Destination(section: section, event: event)) }

  func open(_ destination: Destination) {
    window = main.prepare(destination)
    window.setFrameAutosaveName("")  // no deja su tamaño en las preferencias de quien corre las pruebas
    check(!window.isVisible, "salió en la pantalla")
  }

  /// Con la lista de la izquierda, o con el teclado.
  func pick(_ section: Section) {
    let item = NSMenuItem()
    item.tag = Section.allCases.firstIndex(of: section)!
    main.pickSection(item)
    if section != .log { check(wait { table == nil }, "sigue en «Registro»") }
  }

  /// Lo que la persona escribe en «Buscar».
  func search(_ text: String) {
    let field = walk(window.contentView!).compactMap { $0 as? NSTextField }.first(where: \.isEditable)!
    field.stringValue = text
    field.delegate!.controlTextDidChange!(Notification(name: NSControl.textDidChangeNotification, object: field))
  }

  var table: NSTableView? {
    walk(window.contentView!).compactMap { $0 as? NSTableView }.first { $0.tableColumns.count == 3 }
  }

  /// Las filas marcadas, con el evento que muestra cada una.
  var marked: [String] { table?.selectedRowIndexes.compactMap { event($0) } ?? [] }

  /// Los que se ven enteros, debajo de los títulos de las columnas.
  var seen: [String] {
    window.layoutIfNeeded()
    guard let table, let clip = table.enclosingScrollView?.contentView else { return [] }
    var space = clip.bounds
    space.origin.y += clip.contentInsets.top
    space.size.height -= clip.contentInsets.top
    return (0..<table.numberOfRows).filter {
      let row = table.rect(ofRow: $0)
      return row.minY >= space.minY - 0.5 && row.maxY <= space.maxY + 0.5
    }.compactMap { event($0) }
  }

  private func event(_ row: Int) -> String? {
    monitor.rows.indices.contains(row) ? monitor.rows[row].event.id : nil
  }

  /// La celda con la fecha de ese evento.
  func date(of event: String) -> NSView {
    table!.view(atColumn: 0, row: monitor.rows.firstIndex { $0.has(event) }!, makeIfNecessary: false)!
  }

  /// Lo que hace la persona con la rueda del ratón.
  func turnWheel() {
    let turn = CGEvent(scrollWheelEvent2Source: nil, units: .line, wheelCount: 1, wheel1: -40, wheel2: 0, wheel3: 0)!
    table!.enclosingScrollView!.scrollWheel(with: NSEvent(cgEvent: turn)!)
  }

  /// La tecla Fin, con la tabla elegida.
  func pressEnd() {
    window.makeFirstResponder(table)
    window.sendEvent(NSEvent.keyEvent(
      with: .keyDown, location: .zero, modifierFlags: .function, timestamp: 0, windowNumber: window.windowNumber,
      context: nil, characters: "\u{f72b}", charactersIgnoringModifiers: "\u{f72b}", isARepeat: false, keyCode: 119)!)
  }

  /// La fila de ese evento se ve entera, es la única marcada y sigue así con la lectura siguiente.
  func shows(_ event: String, _ step: String, line: UInt = #line) {
    func isThere() -> Bool { marked == [event] && seen.contains(event) }
    func found() -> String {
      "\(monitor.rows.count) filas, \(step): se pidió \(event), están a la vista \(seen) y marcados \(marked)"
    }
    check(wait(until: isThere), found(), line: line)
    read()
    check(wait(until: isThere), "después de leer, " + found(), line: line)
  }

  /// macOS avisa una sola vez que se cierra una ventana que no se ha mostrado. Aquí se abre y se cierra varias veces, y
  /// el aviso lo manda la prueba.
  func close(line: UInt = #line) {
    NotificationCenter.default.post(name: NSWindow.willCloseNotification, object: window)
    check(!monitor.showsLog, "cerrada, sigue leyendo el registro", line: line)
  }
}

// --- La fila del evento que se pidió ---

func arrive(_ count: Int) {
  let old = "e\(count / 5)", middle = "e\(count / 2)", recent = "e\(count * 4 / 5)"
  let stage = Stage(events: count)
  stage.open(.log, middle)
  stage.shows(middle, "la primera vez")
  stage.open(.log, old)
  stage.shows(old, "ya en «Registro»")
  stage.open(.log, recent)
  stage.shows(recent, "ya en «Registro», hacia arriba")

  for section in [Section.overview, .settings] {
    stage.pick(section)
    stage.open(.log, old)
    stage.shows(old, "desde \(section.name)")
    stage.pick(section)
    stage.pick(.log)
    stage.shows(old, "volver desde \(section.name)")
  }

  stage.pick(.overview)
  stage.add(30)
  stage.open(.log, old)
  stage.shows(old, "con 30 nuevos arriba")
  stage.close()
  stage.open(.log, middle)
  stage.shows(middle, "cerrada y abierta otra vez")
  stage.close()

  stage.open(.overview)
  stage.open(.log, old)
  stage.shows(old, "desde «Estado», recién abierta")
  stage.window.setContentSize(NSSize(width: 900, height: 560))
  stage.shows(old, "con la ventana más chica")
  stage.close()
}

/// Lo que hace la persona manda.
func testNobodyIsTakenBack() {
  let stage = Stage(events: 300)
  stage.open(.log, "e60")
  stage.shows("e60", "la primera vez")

  // Se desplaza y llegan otros.
  stage.table!.scrollRowToVisible(0)
  stage.add(5)
  stage.read()
  check(stage.seen.contains("e304"), "se la llevó a \(stage.seen)")
  check(stage.marked == ["e60"], "marcados: \(stage.marked)")

  // Elige otra. En esta prueba, elegir una fila es lo mismo que un clic.
  let row = stage.monitor.rows.firstIndex { $0.has("e302") }!
  stage.table!.selectRowIndexes([row], byExtendingSelection: false)
  stage.add(1)
  stage.shows("e302", "la que eligió la persona")

  // Vuelve a pulsar la misma notificación.
  stage.open(.log, "e60")
  stage.shows("e60", "otra vez el mismo evento")
  stage.table!.scrollRowToVisible(0)
  stage.open(.log, "e60")
  stage.shows("e60", "el mismo evento, después de desplazarse")
  stage.close()
}

/// Sin ninguna elegida no hay fila a la que llegar. Si la persona se desplaza, tampoco se la lleva la que se elige
/// después.
func testScrollingLetsGo() {
  let stage = Stage(events: 300)
  for (way, scroll) in [("la rueda", stage.turnWheel), ("la tecla Fin", stage.pressEnd)] {
    stage.stop()
    stage.read()
    stage.open(.log)
    stage.read()
    check(stage.marked.isEmpty && stage.seen.first == "e299", "\(way): \(stage.marked), \(stage.seen)")
    scroll()
    let first = stage.seen.first
    check(first != "e299", "\(way) no desplaza")
    stage.review()
    stage.read()
    check(wait { stage.marked == ["e299"] }, "\(way): no se eligió el más nuevo, sino \(stage.marked)")
    check(stage.seen.first == first, "\(way): estaba en \(first ?? ""), y se la llevó a \(stage.seen)")
    stage.close()
    stage.open(.settings)  // al volver, la tabla es otra
    stage.pick(.overview)
  }
  stage.close()
}

// --- Lo que dice cada fila ---

/// Así pide los textos un lector de pantalla. Sin esto, SwiftUI no los prepara.
func turnOnReader() {
  let turnOn = "accessibilitySetValue:forAttribute:"
  NSApp.perform(Selector(turnOn), with: true, with: "AXEnhancedUserInterface")
}

/// Lo que contesta un elemento a un lector de pantalla. Los de SwiftUI lo hacen sin declararlo.
func ask(_ element: NSObject, _ name: String) -> Any? {
  element.responds(to: Selector((name))) ? element.perform(Selector((name)))?.takeUnretainedValue() : nil
}

/// Los elementos que un lector de pantalla encuentra en una vista, en orden.
func elements(_ element: Any?) -> [NSObject] {
  guard let element = element as? NSObject else { return [] }
  return [element] + (ask(element, "accessibilityChildren") as? [Any] ?? []).flatMap(elements)
}

/// Lo que lee VoiceOver en una vista.
func spoken(_ view: NSView?) -> String {
  elements(view).flatMap { element in
    ["accessibilityLabel", "accessibilityValue"].compactMap { ask(element, $0) as? String }
  }.filter { !$0.isEmpty }.joined(separator: " ")
}

/// En la pantalla, macOS dibuja también filas que todavía no se ven, y después las muestra como estaban. Sin pantalla no
/// lo hace, y la prueba le pide una.
func testEveryDrawnRowIsUpdated() {
  turnOnReader()
  let stage = Stage(events: 300)
  stage.keepOpen(289, reviewed: false)
  stage.open(.log, "e299")
  stage.shows("e299", "la primera")
  let shown = stage.monitor.rows, open = stage.monitor.open
  stage.keepOpen(289, reviewed: true)
  stage.read()

  let table = stage.table!, source = table.delegate as! LogTableSource
  func said(draw: Bool = false) -> String { spoken(table.view(atColumn: 2, row: 10, makeIfNecessary: draw)) }
  source.show(shown, open, Date())
  check(said().isEmpty && said(draw: true) == "Algo número 289 Extensiones", "la fila 10 dice: \(said())")
  source.show(shown, stage.monitor.open, Date())
  check(said() == "Revisada, sigue ahí · Algo número 289 Extensiones", "la fila ya dibujada dice: \(said())")
  check(!stage.seen.contains("e289"), "estaba a la vista")
  stage.close()
}

func reviewButton(_ stage: Stage) -> NSObject? {
  elements(stage.window.contentView).first {
    ask($0, "accessibilityRole") as? String == "AXButton"
      && ask($0, "accessibilityLabel") as? String == "Marcar como revisada"
  }
}

/// Una alerta cambió después de revisarla, y open.json no se pudo escribir: no se ve como revisada, y no hay botón, porque
/// marcaría lo de antes. Si la lista se pierde, una que terminó sigue diciendo qué hacer.
func testListBehindTheLog() {
  turnOnReader()
  let stage = Stage(), alert: [String: Any] = ["key": Stage.key, "level": "alerta", "state": "open"]
  /// Lo que dicen la fila y su detalle, y si tiene el botón.
  func shows(_ row: String, _ parts: [String], hasButton: Bool, _ step: String, line: UInt = #line) {
    func cell() -> String {
      guard let table = stage.table, table.numberOfRows > 0 else { return "" }  // con la Mac ocupada tarda en llenarse
      return spoken(table.view(atColumn: 2, row: 0, makeIfNecessary: true))
    }
    func said() -> String { spoken(stage.window.contentView) }
    func isRight() -> Bool {
      cell().hasPrefix(row) && parts.allSatisfy(said().contains) && (reviewButton(stage) != nil) == hasButton
    }
    check(wait(until: isRight), "\(step), la fila dice: \(cell())\nY el detalle: \(said())", line: line)
  }
  let parts = ["Detalle 1", "Qué hacer: averigua"]
  stage.add(2, alert)
  stage.keepOpen(0, reviewed: false, alert)
  stage.open(.log, "e1")
  shows("Algo número 1 ", parts, hasButton: false, "cambió, y la lista tiene lo de antes")
  stage.keepOpen(0, reviewed: true, alert)
  stage.read()
  shows("Algo número 1 ", parts, hasButton: false, "cambió después de revisarla")
  stage.keepOpen(1, reviewed: false, alert)
  stage.read()
  shows("Algo número 1 ", parts, hasButton: true, "con la lista al día")

  stage.add(1, alert.merging([
    "state": "resolved", "title": "Ya no se ve, y nadie la revisó: Algo número 1", "action": NSNull(),
  ]) { $1 })
  stage.breakOpen()
  stage.read()
  shows("Algo número 1 Extensiones  · Ya no se ve desde ", ["Qué hacer: averigua"], hasButton: false, "sin la lista")
  stage.close()
}

/// Una alerta que terminó sin que nadie la revise es una sola fila. Se llega a ella con el aviso de cuando apareció, y ahí
/// mismo se marca como revisada.
func testEndedAlertInOneRow() {
  turnOnReader()
  let stage = Stage(), start = Date().addingTimeInterval(-7200)  // events.py quita del registro lo de hace 90 días
  func at(_ number: Int, _ changes: [String: Any] = [:]) -> [String: Any] {
    changes.merging(["ts": stage.iso(start.addingTimeInterval(Double(number) * 60))]) { $1 }
  }
  let end = at(61, [
    "key": Stage.key, "level": "alerta", "title": "Ya no se ve, y nadie la revisó: Algo número 60", "state": "resolved",
  ])
  for number in 0..<60 { stage.add(1, at(number)) }
  stage.add(1, at(60, ["key": Stage.key, "level": "alerta", "state": "open"]))
  stage.add(1, end.merging(["action": NSNull()]) { $1 })  // «Qué hacer» queda solo en open.json
  for number in 62..<102 { stage.add(1, at(number)) }
  stage.keepOpen(61, reviewed: false, end)
  for event in ["e61", "e60"] {
    stage.open(.log, event)
    stage.shows("e60", "con el aviso de \(event)")
  }
  check(stage.table!.numberOfRows == 101, "hay \(stage.table!.numberOfRows) filas")

  func cell(_ column: Int) -> String { spoken(stage.table!.view(atColumn: column, row: 40, makeIfNecessary: true)) }
  check(cell(1) == "ALERTA", "el tipo dice: \(cell(1))")
  let line = cell(2)
  check(
    line.hasPrefix("Algo número 60 Extensiones") && line.contains(" · Ya no se ve desde ")
      && line.hasSuffix(" (duró 1 min)"), "la fila dice: \(line)")

  func said() -> String { spoken(stage.window.contentView) }
  func button() -> NSObject? { reviewButton(stage) }
  check(wait { button() != nil }, "sin el botón: \(said())")
  check(said().contains("Qué hacer: averigua") && !said().contains("Lo marcaste"), "el detalle dice: \(said())")
  _ = (button() as AnyObject?)?.accessibilityPerformPress?()
  check(wait { stage.monitor.open.entries.isEmpty }, "no se marcó")
  check(wait { button() == nil && said().contains("Lo marcaste como revisado") }, "marcada, dice: \(said())")
  check(!said().contains("Qué hacer: averigua"), "ya no hay nada que hacer: \(said())")
  stage.shows("e60", "ya revisada")
  check(stage.table!.numberOfRows == 101, "la nota es otra fila")
  stage.close()
}

/// Los puntos de la izquierda de una vista, dibujada con ese ancho.
func draw(_ view: NSView, width: CGFloat, keep: CGFloat) -> Data {
  let size = view.frame.size
  view.setFrameSize(NSSize(width: width, height: size.height))
  view.layoutSubtreeIfNeeded()
  let part = NSRect(x: 0, y: 0, width: keep, height: size.height)
  let image = view.bitmapImageRepForCachingDisplay(in: part)!
  view.cacheDisplay(in: part, to: image)
  view.setFrameSize(size)
  return image.tiffRepresentation!
}

/// La fecha de otro año es más larga. En enero la tienen todos los eventos de diciembre.
func testDatesAreWhole() {
  let stage = Stage()
  for day in ["2024-02-28T10:20:30", "2025-09-24T22:48:58", "2025-12-24T20:20:20"] {
    stage.add(1, ["ts": day + "+00:00"])
  }
  stage.add(1, ["ts": stage.iso(Date())])
  stage.open(.log, "e3")
  for (window, column) in [(900.0, 100.0), (960, 130), (1280, 130)] {
    stage.window.setContentSize(NSSize(width: window, height: 560))
    stage.shows("e3", "con \(window) puntos")
    for event in ["e0", "e1", "e2", "e3"] {
      let cell = stage.date(of: event), width = cell.frame.width
      check(width == column, "con \(window) puntos, la columna mide \(width)")
      check(
        draw(cell, width: width, keep: width) == draw(cell, width: 400, keep: width),
        "con \(window) puntos, la fecha de \(event) no se ve entera")
    }
  }
  stage.close()
}

// --- El alto ---

/// Lo más apretado que puede haber, con la ventana del tamaño más chico: los filtros en dos filas, la nota de que no se
/// ve todo, el consejo más largo, y una fila con todo larguísimo, también su historia.
func testTightWindow() {
  let stage = Stage()
  for level in ["alerta", "cambio", "aviso"] { stage.add(1700, ["level": level]) }
  func long(_ text: String) -> String { String(repeating: text, count: 80) }
  func change(_ number: Int, _ action: String) {
    stage.add(1, [
      "title": long("título "), "detail": "\(number) " + long("detalle "), "action": action,
      "state": "open", "key": Stage.key,
    ])
  }
  for number in 1...30 { change(number, long("haz esto. ")) }
  stage.add(9)
  stage.open(.log, "e5100")
  stage.window.setContentSize(NSSize(width: 900, height: 560))
  stage.askInVain()
  stage.shows("e5129", "en la ventana más chica")
  check(stage.seen.count >= 2, "solo se ve \(stage.seen)")

  func place(_ view: NSView) -> NSRect { view.convert(view.bounds, to: nil) }  // el 0 es el borde de abajo
  /// Los botones y «Qué hacer», enteros. Devuelve el alto de los dos recuadros que se desplazan: el detalle y la historia.
  func boxes(actionLines: CGFloat, line: UInt = #line) -> [CGFloat] {
    let views = walk(stage.window.contentView!)
    let buttons = views.compactMap { $0 as? NSButton }.map(place), lowest = buttons.map(\.minY).min() ?? -1
    check(buttons.count == 3 && lowest >= 0, "los botones se salen: \(buttons)", line: line)
    let action = views.compactMap { $0 as? NSTextField }.filter { $0.stringValue.hasPrefix("Qué hacer: haz esto") }
    check(action.count == 1, "«Qué hacer» está \(action.count) veces", line: line)
    let space = place(action[0])
    check(
      space.height >= actionLines * 15 && space.minY >= lowest + 24, "«Qué hacer» no se ve entero: \(space), \(buttons)",
      line: line)
    return views.compactMap { $0 as? NSScrollView }.filter { !($0 is LogScroll) && place($0).minX > 200 }.map {
      place($0).height
    }
  }
  let least = boxes(actionLines: 8)
  check(least.allSatisfy { $0 == 0 || $0 >= 16 }, "se ve una tira de letras: \(least)")
  // Con la acción más larga que escribe el programa, de 291 letras, se leen los dos: antes se corta el título.
  change(31, String(repeating: "haz esto. ", count: 30))
  stage.shows("e5139", "con otra acción")
  let usual = boxes(actionLines: 3)
  check(usual.count == 2 && usual.allSatisfy { $0 >= 24 }, "los recuadros quedaron así: \(usual)")
  stage.close()
}

// --- Cuándo se lee el registro ---

func testReadsOnlyInTheLog() {
  let stage = Stage(events: 3)
  func reads(_ expected: Bool, _ step: String, line: UInt = #line) {
    check(stage.monitor.showsLog == expected, "\(step): \(expected ? "no lee" : "lee") el registro", line: line)
  }
  reads(false, "sin abrir")
  check(stage.monitor.events.isEmpty, "leyó el registro sin abrir la ventana")
  stage.open(.overview)
  reads(false, "en «Estado»")
  for section in Section.allCases {
    stage.pick(section)
    reads(section == .log, section.name)
  }
  stage.open(.log, "e1")
  reads(true, "con un evento")
  stage.open(.overview)
  reads(true, "abierta, pasa adelante sin cambiar de sección")
  stage.close()
  stage.pick(.log)
  reads(false, "cerrada, ⌘2 no hace nada")
  stage.open(.overview)
  reads(false, "abierta otra vez, en «Estado»")
  stage.close()
  stage.open(.log)
  reads(true, "abierta en «Registro»")
  stage.close()
}

/// Al volver a «Registro», lo que se buscó antes no esconde nada.
func testLogComesBackWhole() {
  let stage = Stage(events: 40)
  func rows(_ expected: Int, _ step: String, line: UInt = #line) {
    check(wait { stage.table?.numberOfRows == expected }, "\(step): \(stage.table?.numberOfRows ?? 0) filas", line: line)
  }
  stage.open(.log)
  rows(40, "al abrir")
  stage.search("número 7")
  rows(1, "al buscar")
  stage.pick(.log)
  stage.monitor.refresh()
  check(!wait(1) { stage.table?.numberOfRows != 1 }, "sin salir de «Registro», se borró lo que buscaba")
  stage.pick(.settings)
  stage.add(1)
  stage.pick(.log)
  rows(41, "al volver")
  stage.close()
}

// --- La vigilancia se detiene ---

/// Un «Todo limpio» elegido antes haría creer que todo está bien.
func testStopLeavesCleanEvent() {
  let stage = Stage(events: 2)
  let clean = ["level": "limpio", "title": "22 revisiones completas desde las 07:00", "state": "point"]
  stage.add(1, clean)
  stage.open(.log, "e2")
  stage.shows("e2", "el limpio")
  stage.pick(.settings)
  stage.stop()
  stage.read()
  stage.pick(.log)
  stage.read()
  check(stage.marked.isEmpty, "se detuvo con la persona en otra sección, y sigue elegido \(stage.marked)")

  // Se detiene, vuelve y se detiene otra vez, todo en otra sección.
  stage.open(.log, "e2")
  stage.shows("e2", "la persona lo eligió con la vigilancia detenida")
  stage.pick(.settings)
  stage.review()
  stage.read()
  stage.stop()
  stage.read()
  stage.pick(.log)
  stage.read()
  check(stage.marked.isEmpty, "se detuvo dos veces, y sigue elegido \(stage.marked)")

  // Y si al volver la vigilancia ya funciona, se elige otra vez, y se llega a la fila.
  stage.open(.log, "e2")
  stage.shows("e2", "el limpio, otra vez")
  stage.pick(.settings)
  stage.review()
  stage.read()
  stage.stop()
  stage.read()
  stage.add(20)
  stage.review()
  stage.read()
  stage.pick(.log)
  check(wait { stage.marked.count == 1 }, "no se eligió ninguno")
  stage.shows(stage.marked[0], "el que se eligió al volver")

  // Otro tipo de evento se queda.
  stage.open(.log, "e1")
  stage.shows("e1", "un aviso")
  stage.pick(.settings)
  stage.review()
  stage.read()
  stage.stop()
  stage.read()
  stage.pick(.log)
  stage.shows("e1", "un aviso, después de detenerse")
  stage.close()
}

// --- Recomendaciones ---

/// La tarjeta de LuLu, con cada programa instalado y con la casilla. Nunca se pulsa su botón: abriría el navegador de
/// quien corre las pruebas.
func testRecommendations() {
  turnOnReader()
  var saved: [Reminder] = []
  let first = Reminder(next: Date().addingTimeInterval(-60), isOff: false)
  let reminder = SavedReminder(first) { saved.append($0) }, stage = Stage(reminder: reminder)
  stage.open(.recommendations)

  let card = ["LuLu, un cortafuegos gratis", luluAdvice.text], button = "Abrir la página oficial"
  let steps = ["Al configurarlo"] + luluAdvice.steps.map { $0.replacingOccurrences(of: "`", with: "") }
  let box = "No me interesa, no me lo recuerdes"
  let notes = ["Ya lo tienes", "Ya tienes Little Snitch, que hace lo mismo"]
  /// La tarjeta dice eso, y nada de lo demás.
  func shows(_ parts: [String], _ step: String, line: UInt = #line) {
    func said() -> String { spoken(stage.window.contentView) }
    func isRight() -> Bool {
      let text = said()
      return (card + steps + [button, box] + notes + browserAdvice).allSatisfy {
        text.contains($0) == (parts.contains($0) || browserAdvice.contains($0))
      }
    }
    check(wait(until: isRight), "\(step) dice: \(said())", line: line)
  }
  func checkbox() -> NSObject? {
    elements(stage.window.contentView).first { ask($0, "accessibilityRole") as? String == "AXCheckBox" }
  }
  func isMarked() -> Bool? { (checkbox().flatMap { ask($0, "accessibilityValue") } as? NSNumber)?.boolValue }
  func press() { _ = (checkbox() as AnyObject?)?.accessibilityPerformPress?() }

  shows(card + steps + [button, box], "sin ninguno")
  check(isMarked() == false, "la casilla está marcada")
  press()
  check(wait { isMarked() == true }, "la casilla no se marcó")
  check(saved == [Reminder(next: first.next, isOff: true)], "se guardó \(saved)")
  press()
  check(wait { isMarked() == false }, "la casilla no se desmarcó")
  let next = saved.last?.next?.timeIntervalSinceNow ?? 0
  check(saved.count == 2 && saved[1].isOff == false && abs(next - 30 * 86400) < 60, "se guardó \(saved)")
  reminder.update { _ in }
  check(saved.count == 2, "se guarda sin que cambie nada")

  let programs = folder + "/root/Applications/"
  /// Con la persona en otra sección. Se busca al volver, y no un minuto después.
  func install(_ name: String) {
    stage.pick(.settings)
    try! FileManager.default.createDirectory(atPath: programs + name, withIntermediateDirectories: true)
    stage.pick(.recommendations)
  }
  install("LuLu.app")
  shows(card + steps + [button, notes[0]], "con LuLu")
  install("Little Snitch.app")
  shows(card + [notes[1]], "con los dos")
  stage.close()
}

/// Las filas de los navegadores, con sus botones, y la marca de la lista. Un lector de pantalla oye cada fila entera, con
/// el estado en palabras.
func testBrowsers() {
  turnOnReader()
  // Con LuLu instalado no queda ninguna recomendación pendiente: la marca de la lista es solo por lo que falta revisar.
  try! FileManager.default.createDirectory(
    atPath: folder + "/root/Applications/LuLu.app", withIntermediateDirectories: true)
  let stage = Stage(), intro = "Así están hoy los navegadores de esta Mac. Se revisan cada 5 minutos."
  let mark = "Recomendaciones, hay algo por revisar", button = "Copiar la dirección de las extensiones de"
  let isOn = "El modo desarrollador está encendido", there = "Se apaga en chrome://extensions, arriba a la derecha."
  /// Lo que dice la lista de secciones. Sin pantalla, macOS no arma sus filas: la prueba se las pide.
  func list() -> String {
    guard let list = walk(stage.window.contentView!).compactMap({ $0 as? NSTableView }).first else { return "" }
    return (0..<list.numberOfRows).map { spoken(list.view(atColumn: 0, row: $0, makeIfNecessary: true)) }
      .joined(separator: "; ")
  }
  func shows(_ parts: [String], but others: [String], _ step: String, line: UInt = #line) {
    func said() -> String { list() + " " + spoken(stage.window.contentView) }
    func isRight() -> Bool {
      let text = said()
      return (parts + browserAdvice).allSatisfy(text.contains) && !others.contains(where: text.contains)
    }
    check(wait(until: isRight), "\(step) dice: \(said())", line: line)
  }

  stage.open(.recommendations)
  shows(["Falta una revisión completa reciente."], but: [intro, mark, button, "Todavía"], "sin browsers.json")
  stage.review(fullAgo: nil)
  stage.read()
  shows(["Todavía no se revisan. Falta la próxima revisión completa."], but: [intro, mark, button], "antes de la primera")
  stage.review(fullAgo: 60)
  stage.see([])
  stage.read()
  shows(["No hay navegadores que revisar en esta Mac."], but: [intro, mark, button, "Todavía"], "sin navegadores")
  stage.keepOpen(1, reviewed: false, ["code": "developer_mode", "section": 12, "detail": "Chrome «Perfil 1» permite."])
  stage.see(nil)
  stage.read()
  shows([intro, mark, "Chrome, Revisa 1 cosa, \(isOn). \(there)"], but: ["Todavía", "No hay navegadores"], "recién actualizada")
  stage.see([("Chrome", true), ("Brave", false)], uncovered: ["Safari"])
  stage.read()
  shows([
    intro, mark, button + " Chrome", "Chrome, Revisa 1 cosa, 2 perfiles, 14 extensiones, \(isOn) en «Perfil 1». \(there)",
    "Brave, Cumple, 2 perfiles, 14 extensiones",
    "Safari, No se revisa, Mira sus extensiones en Safari › Settings › Extensions.",
  ], but: [button + " Brave", "No hay navegadores", "`", "\u{2060}"], "con uno por revisar")
  let times = spoken(stage.window.contentView).components(separatedBy: "Revisa 1 cosa").count - 1
  check(times == 1, "el estado de Chrome se lee \(times) veces")
  stage.pick(.settings)
  check(wait { list() == "Estado; Registro, 1 sin revisar; Protecciones; Repositorios; \(mark); Ajustes; Información" }, "la lista dice: \(list())")
  stage.pick(.recommendations)
  stage.keepOpen(1, reviewed: true, ["code": "developer_mode", "section": 12, "detail": "Chrome «Perfil 1» permite."])
  stage.read()
  shows(["Chrome, Aceptado, 2 perfiles, 14 extensiones, \(isOn), y lo aceptaste."], but: [mark, button], "aceptado")
  stage.stop()
  stage.review()
  stage.read()
  stage.stop()
  stage.review()
  stage.read()
  shows(["Chrome, No se pudo revisar, Falta una revisión completa reciente.", "Brave, No se pudo revisar"],
    but: [mark, button, "Cumple"], "sin otra revisión completa")
  stage.close()

  // El botón copia la dirección, y nada más.
  var copied: [String] = []
  stage.keepOpen(1, reviewed: false, ["code": "developer_mode", "section": 12, "detail": "Chrome «Perfil 1» permite."])
  stage.see([("Chrome", true)])
  stage.read()
  let window = NSWindow(
    contentRect: NSRect(x: 0, y: 0, width: 700, height: 900), styleMask: [], backing: .buffered, defer: true)
  window.contentView = NSHostingView(rootView: RecommendationsView(
    monitor: stage.monitor, reminder: SavedReminder(Reminder(next: nil, isOff: false)) { _ in }) { copied.append($0) })
  func copy() -> NSObject? {
    elements(window.contentView).first {
      ask($0, "accessibilityRole") as? String == "AXButton" && ask($0, "accessibilityLabel") as? String == button + " Chrome"
    }
  }
  check(wait { copy() != nil }, "falta el botón: \(spoken(window.contentView))")
  _ = (copy() as AnyObject?)?.accessibilityPerformPress?()
  check(wait { !copied.isEmpty } && copied == ["chrome://extensions"], "copió \(copied)")

  // Una dirección no se parte: en ese ancho cabe sola, y no cabe nada más en su línea.
  func size(_ text: String, width: CGFloat? = nil) -> CGSize {
    NSHostingView(rootView: draw(text, .callout).fixedSize(horizontal: false, vertical: true).frame(width: width)).fittingSize
  }
  let address = "`chrome://extensions`", alone = size(address)
  let lines = size("x \(address) x", width: alone.width + 1).height / alone.height
  check(lines.rounded() == 3, "ocupa \(lines) líneas")
}

/// El interruptor de «Cuida tu navegador»: apagado no muestra los estados de los navegadores; encendido sin el permiso
/// muestra el paso a paso y los dos botones; con el permiso, las filas de siempre. Aquí nunca se pulsa «Abrir Ajustes…»:
/// abriría los Ajustes del Sistema de quien corre las pruebas.
func testBrowserWatchCard() {
  turnOnReader()
  let stage = Stage(), place = Place(testRoot: folder), toggle = "Vigilar tu navegador"
  let intro = "Así están hoy los navegadores de esta Mac. Se revisan cada 5 minutos."
  let row = "Chrome, Revisa 1 cosa", settings = "Abrir Ajustes de Acceso total al disco", again = "Revisar otra vez"
  let off = browserWatchTexts(.off).note!, needs = browserWatchTexts(.needsPermission).note!
  let steps = browserWatchSteps
  func checkbox() -> NSObject? {
    elements(stage.window.contentView).first {
      ask($0, "accessibilityRole") as? String == "AXCheckBox" && ask($0, "accessibilityLabel") as? String == toggle
    }
  }
  func isWatched() -> Bool? { (checkbox().flatMap { ask($0, "accessibilityValue") } as? NSNumber)?.boolValue }
  func pressToggle() { _ = (checkbox() as AnyObject?)?.accessibilityPerformPress?() }
  func button(_ name: String) -> NSObject? {
    elements(stage.window.contentView).first {
      ask($0, "accessibilityRole") as? String == "AXButton" && ask($0, "accessibilityLabel") as? String == name
    }
  }
  func canPress(_ name: String) -> Bool { (button(name) as AnyObject?)?.isAccessibilityEnabled?() == true }
  func press(_ name: String) { _ = (button(name) as AnyObject?)?.accessibilityPerformPress?() }
  func shows(_ parts: [String], not others: [String], _ step: String, line: UInt = #line) {
    func said() -> String { spoken(stage.window.contentView) }
    func isRight() -> Bool {
      let text = said()
      return parts.allSatisfy(text.contains) && !others.contains(where: text.contains)
    }
    check(wait(until: isRight), "\(step) dice: \(said())", line: line)
  }

  stage.see([("Chrome", true)])
  stage.open(.recommendations)
  shows([toggle, intro, row], not: [off, needs, settings, again], "encendida con el permiso")
  check(isWatched() == true, "el interruptor está apagado")
  check(button(settings) == nil && button(again) == nil, "botones de más con el permiso")

  // Encendida sin el permiso: el paso a paso, y los dos botones se pueden pulsar.
  stage.review(fda: false)
  stage.read()
  shows([toggle, needs] + steps + [settings, again], not: [intro, row, off], "encendida sin el permiso")
  check(wait { canPress(settings) && canPress(again) }, "los botones no se pueden usar")

  // Al aparecer el permiso, «Revisar otra vez» lo lee y vuelven las filas.
  stage.review(fda: true)
  press(again)
  shows([intro, row], not: [needs, settings, again, steps[0]], "después de revisar otra vez")

  // Apagada: la línea dice qué revisa y que no lee ninguno, sin los estados viejos de los navegadores.
  pressToggle()
  check(wait { isWatched() == false }, "no se apagó")
  shows([toggle, off], not: [intro, row, needs, settings, again, "No se pudo revisar"], "apagada")
  check(stage.monitor.browsers.map(\.name) == ["Chrome"], "se borraron los navegadores de la vigilancia")

  // Encendida otra vez sin el permiso: vuelve el paso a paso.
  stage.review(fda: false)
  stage.read()
  pressToggle()
  check(wait { isWatched() == true }, "no se encendió")
  shows([needs, settings], not: [intro, row], "encendida otra vez sin el permiso")

  // Si no se puede cambiar, se dice por qué y el interruptor queda como estaba.
  try! FileManager.default.removeItem(atPath: place.code + "/lib/browser_watch.py")
  let failed = "No se pudo cambiar la vigilancia de tu navegador. Vuelve a instalar mac-code-guard."
  pressToggle()
  shows([failed, toggle, needs], not: [off], "sin browser_watch.py")
  check(isWatched() == true, "cambió visualmente")
}

/// El número amarillo de «Recomendaciones» y la fila «Vigilar tu navegador» de «Estado» y de «Ajustes › General». Ni el
/// número ni la fila cambian el candado ni el estado de la app.
func testBrowserWatchRow() {
  turnOnReader()
  let reminder = SavedReminder(Reminder(next: nil, isOff: false)) { _ in }
  let stage = Stage(reminder: reminder), name = "Vigilar tu navegador"
  let off = "No lee tus navegadores. Se enciende en «Recomendaciones»."
  let on = "Revisa las extensiones y el modo desarrollador de tus navegadores."
  let needs = "Necesita el Acceso total al disco, y el paso a paso está en «Recomendaciones»."
  let lulu = "No me interesa, no me lo recuerdes", permission = "Falta el permiso de Acceso total al disco."
  /// Lo que dice la lista de secciones.
  func list() -> String {
    guard let list = walk(stage.window.contentView!).compactMap({ $0 as? NSTableView }).first else { return "" }
    return (0..<list.numberOfRows).map { spoken(list.view(atColumn: 0, row: $0, makeIfNecessary: true)) }
      .joined(separator: "; ")
  }
  func shows(_ parts: [String], not others: [String], _ step: String, line: UInt = #line) {
    func isRight() -> Bool {
      let said = spoken(stage.window.contentView)
      return parts.allSatisfy(said.contains) && !others.contains(where: said.contains)
    }
    check(wait(until: isRight), "\(step) dice: \(spoken(stage.window.contentView))", line: line)
  }
  func mark(_ text: String, _ step: String, line: UInt = #line) {
    check(wait { list().contains("Recomendaciones, " + text) }, "\(step), la lista dice: \(list())", line: line)
  }
  func checkbox(_ label: String) -> NSObject? {
    elements(stage.window.contentView).first {
      ask($0, "accessibilityRole") as? String == "AXCheckBox" && ask($0, "accessibilityLabel") as? String == label
    }
  }
  func press(_ label: String, _ step: String, line: UInt = #line) {
    check(wait { checkbox(label) != nil }, "\(step): falta «\(label)»", line: line)
    _ = (checkbox(label) as AnyObject?)?.accessibilityPerformPress?()
  }
  /// El candado, que no depende de nada de esto.
  func sameState(_ step: String, line: UInt = #line) {
    check(stage.monitor.report.state == .ok, "\(step): el candado cambió a \(stage.monitor.report.state)", line: line)
  }

  // Encendida con su permiso, y con LuLu pendiente: el número es uno, la fila dice que está activa, y nada es urgente.
  stage.open(.overview)
  mark("1 recomendación pendiente", "sin LuLu")
  shows(["Todo limpio", "\(name), Activa, \(on)"], not: [permission, "Acceso total al disco", "Se da en Ajustes del Sistema"],
    "encendida con el permiso")
  sameState("encendida con el permiso")
  check(stage.monitor.report.urgent == nil, "no hay nada urgente")

  // Al quedarse sin el permiso, la fila lo dice y el aviso pide abrir Ajustes. El número pasa a dos: la opción está pendiente.
  stage.review(fda: false)
  stage.read()
  mark("2 recomendaciones pendientes", "encendida sin el permiso")
  shows([permission, "\(name), Falta el permiso, \(needs)"], not: [off], "sin el permiso")
  sameState("sin el permiso")

  // «Ajustes › General» muestra la misma fila, con su botón. «Notificaciones» sigue debajo.
  stage.pick(.settings)
  shows(["\(name), Falta el permiso, \(needs)", "Abrir Ajustes de \(name)", "Notificaciones,"], not: [], "en Ajustes")

  // Si la persona dice que LuLu no le interesa, el número baja a uno: queda la opción.
  stage.pick(.recommendations)
  press(lulu, "en «Recomendaciones»")
  check(wait { reminder.current.isOff }, "no se marcó la casilla de LuLu")
  mark("1 recomendación pendiente", "con LuLu descartado")

  // Con el permiso de vuelta y LuLu descartado no queda ninguna; sin nada de navegador por revisar, no hay marca.
  stage.review(fda: true)
  stage.read()
  check(wait { list() == "Estado; Registro; Protecciones; Repositorios; Recomendaciones; Ajustes; Información" },
    "sin recomendaciones pendientes, la lista dice: \(list())")

  // Con algo de un navegador sin revisar y ninguna recomendación pendiente, queda el «!».
  let finding: [String: Any] = ["code": "developer_mode", "section": 12, "detail": "Chrome «Perfil 1» permite."]
  stage.keepOpen(1, reviewed: false, finding)
  stage.see([("Chrome", true)])
  stage.read()
  check(
    wait { list() == "Estado; Registro, 1 sin revisar; Protecciones; Repositorios; "
      + "Recomendaciones, hay algo por revisar; Ajustes; Información" }, "con algo por revisar, la lista dice: \(list())")
  stage.keepOpen(1, reviewed: true, finding)
  stage.read()
  check(
    wait { list() == "Estado; Registro; Protecciones; Repositorios; Recomendaciones; Ajustes; Información" },
    "revisado, la lista dice: \(list())")

  // Apagada: la fila dice que está apagada, y sin el permiso no hay ningún aviso urgente ni falta nada.
  stage.pick(.recommendations)
  press(name, "la opción")
  stage.review(fda: false)
  stage.read()
  stage.pick(.overview)
  shows(["Todo limpio", "\(name), Apagada, \(off)"],
    not: [permission, "Acceso total al disco", "Se da en Ajustes del Sistema"], "apagada sin el permiso")
  sameState("apagada sin el permiso")
  check(stage.monitor.report.urgent == nil, "apagada, no hay nada urgente")
  mark("1 recomendación pendiente", "apagada: la opción sigue pendiente")

  // Y en «Ajustes» no hay botón: no falta ningún permiso.
  stage.pick(.settings)
  shows(["\(name), Apagada, \(off)"], not: ["Abrir Ajustes de \(name)"], "en Ajustes, apagada")
  stage.close()
}

// --- La espera ---

/// «Ajustes» en una ventana que nunca se muestra, con lo que se le contesta a cada cuadro y a la contraseña.
final class WaitStage {
  let monitor: Monitor
  let window = NSWindow(
    contentRect: NSRect(x: 0, y: 0, width: 700, height: 900), styleMask: [], backing: .buffered, defer: true)
  private(set) var boxes: [[String]] = []  // el título, el texto y los botones de cada cuadro
  private(set) var copied: [String] = []
  private(set) var opened: [String] = []  // lo que se abrió con la Terminal
  private(set) var uninstall: UninstallActions!
  private(set) var updates: UpdateActions!
  var isAdministrator = true
  private var follow: (Bool) -> Void = { _ in }
  private var finish: (Bool) -> Void = { _ in }

  init(_ place: Place, script: @escaping (String) -> ScriptAnswer) {
    monitor = Monitor(place: place, script: script)
    let copy: (String) -> Void = { [unowned self] in copied.append($0) }
    let ask: WaitActions.Ask = { [unowned self] title, text, buttons, then in
      boxes.append([title, text] + buttons)
      follow = then
    }
    uninstall = UninstallActions(
      monitor, copy: copy, open: { [unowned self] in (opened, finish) = (opened + [$0], $1) }, ask: ask)
    updates = UpdateActions(
      monitor, copy: copy, open: { [unowned self] in (opened, finish) = (opened + [$0], $1) },
      isAdministrator: { [unowned self] in isAdministrator }, ask: ask)
    window.contentView = NSHostingView(rootView: SettingsView(
      monitor: monitor, choice: WindowChoice(), notifier: Notifier(), icon: IconSwitch(isOn: true),
      wait: WaitActions(monitor, copy: copy, ask: ask), updates: updates, uninstall: uninstall,
      showIcon: { _ in }, open: { _ in }))
    monitor.start()
  }

  var menu: NSPopUpButton? { walk(window.contentView!).compactMap { $0 as? NSPopUpButton }.first }
  var said: String { spoken(window.contentView) }

  /// Las líneas del menú. SwiftUI las pone cuando se va a abrir.
  var choices: [String] {
    guard let menu, let coordinator = menu.menu?.delegate else { return [] }
    _ = (coordinator as AnyObject).perform(Selector(("popUpButtonCell:willShowMenu:")), with: menu.cell, with: menu.menu)
    return menu.itemTitles
  }

  /// La persona elige esa línea.
  func choose(_ title: String, line: UInt = #line) {
    check(wait { menu?.isEnabled == true }, "el menú no se puede usar", line: line)
    let lines = choices
    guard let index = lines.firstIndex(of: title) else { return check(false, "no está «\(title)» en \(lines)", line: line) }
    menu!.selectItem(at: index)
    menu!.menu!.performActionForItem(at: index)
  }

  /// Contesta el último cuadro.
  func answer(_ follows: Bool) { follow(follows) }

  /// macOS dice si pudo abrir la Terminal.
  func terminalOpens(_ opens: Bool) { finish(opens) }

  func shows(_ title: String, _ step: String, isEnabled: Bool = true, line: UInt = #line) {
    func isRight() -> Bool { menu?.title == title && menu?.isEnabled == isEnabled }
    check(wait(until: isRight), "\(step), el menú dice \(menu?.title ?? "nada")", line: line)
    check(!wait(0.3) { !isRight() }, "\(step), el menú cambió a \(menu?.title ?? "nada")", line: line)
  }
}

func testNpmGuardSwitch() {
  turnOnReader()
  let place = Place(testRoot: folder)
  let stage = WaitStage(place) { _ in fatalError("No necesita administrador") }
  let monitor = stage.monitor, file = place.data + "/npm-guard-state"
  monitor.showsNpmGuard = true
  func toggle() -> NSObject? {
    elements(stage.window.contentView).first {
      ask($0, "accessibilityLabel") as? String == "Activar npm-guard" &&
        ask($0, "accessibilityRole") as? String == "AXCheckBox"
    }
  }
  func checked() -> Bool? { (toggle().flatMap { ask($0, "accessibilityValue") } as? NSNumber)?.boolValue }
  func press() { _ = (toggle() as AnyObject?)?.accessibilityPerformPress?() }
  check(wait { checked() == true }, "encendido de fábrica")
  press()
  check(wait { stage.boxes.last?[1].contains("Yarn 1") == true }, "explica el riesgo")
  stage.answer(false)
  check(!wait(0.3) { FileManager.default.fileExists(atPath: file) }, "cancelar no guarda")
  check(wait { checked() == true }, "al cancelar sigue encendido")
  let result = run(place.words(for: .setNpmGuard(false)), environment: place.environment)
  check(result.code == 0, "cambio externo")
  monitor.refresh()
  check(wait { checked() == false && monitor.report.rows.contains { $0.kind == .npmGuard && $0.label == "Apagado" } },
        "la Terminal cambia Ajustes y Estado")
  press()
  check(wait { checked() == true }, "reactivar sin preguntar")
  try! FileManager.default.removeItem(atPath: file)
  try! FileManager.default.createDirectory(atPath: file, withIntermediateDirectories: true)
  press()
  stage.answer(true)
  check(wait { monitor.npmGuardProblem != nil && checked() == true }, "no se pudo guardar")
}

/// El botón que un lector de pantalla encuentra con ese nombre.
func button(_ name: String, in window: NSWindow) -> AnyObject? {
  elements(window.contentView).first {
    ask($0, "accessibilityLabel") as? String == name && ask($0, "accessibilityRole") as? String == "AXButton"
  }
}

func testUninstall() {
  turnOnReader()
  let mac = Stage(), place = Place(testRoot: folder)
  let stage = WaitStage(place) { _ in fatalError("La app no pide la contraseña") }
  let question = [
    "Desinstalar mac-code-guard",
    "Se abrirá la Terminal, donde eliges si dejas las protecciones de npm, pnpm, bun y yarn. Se borran el registro y tu lista de dominios y archivos.",
    "Abrir la Terminal", "Cancelar",
  ]
  let refusal = [
    "No se puede desinstalar",
    "Hay una alerta sin resolver, y desinstalar borra el registro de lo que pasó. Atiéndela antes.",
  ]
  func press(line: UInt = #line) {
    check(
      wait { button("Desinstalar…", in: stage.window)?.isAccessibilityEnabled?() == true },
      "no se puede pulsar: \(stage.said)", line: line)
    _ = button("Desinstalar…", in: stage.window)?.accessibilityPerformPress?()
  }
  func boxes(_ expected: [[String]], _ step: String, line: UInt = #line) {
    check(stage.boxes == expected, "\(step): \(stage.boxes)", line: line)
  }

  // Una pregunta aunque se pulse dos veces, y cancelar no abre nada.
  press()
  stage.uninstall.start()  // el segundo clic, antes de que el botón se apague
  boxes([question], "dos clics")
  stage.answer(false)
  check(stage.opened.isEmpty, "canceló y abrió \(stage.opened)")

  // Al aceptar se abre una sola vez, el archivo instalado.
  press()
  stage.answer(true)
  stage.uninstall.start()
  boxes([question, question], "mientras se abre")
  check(stage.opened == [place.code + "/install/uninstall.command"], "\(stage.opened)")
  stage.terminalOpens(true)
  boxes([question, question], "se abrió")

  // Si no se pudo, queda el comando para copiarlo.
  press()
  stage.answer(true)
  stage.terminalOpens(false)
  let command = "zsh \"\(place.code)/install/uninstall.zsh\""
  check(
    stage.boxes.last == ["No se pudo abrir la Terminal", "Ábrela tú y pega esto:\n\n\(command)", "Copiar", "Cerrar"],
    "\(stage.boxes.last ?? [])")
  stage.answer(true)
  check(stage.copied == [command], "\(stage.copied)")

  // La alerta aparece con la pregunta a la vista.
  press()
  mac.keepOpen(1, reviewed: false, ["level": "alerta"])
  stage.monitor.refresh()
  check(wait { stage.monitor.hasUnresolvedAlert }, "no se vio la alerta")
  let before = stage.boxes
  stage.answer(true)
  boxes(before + [refusal], "con una alerta nueva")
  press()
  boxes(before + [refusal, refusal], "con la alerta de antes")
  check(stage.opened.count == 2, "abrió la Terminal con una alerta: \(stage.opened)")

  // «Desinstalar…» del menú, en la ventana más chica: se llega hasta el botón, también desde la otra parte de «Ajustes».
  func isSeen() -> Bool {
    guard let frame = button("Desinstalar…", in: mac.window)?.accessibilityFrame?(), !frame.isEmpty else { return false }
    return mac.window.contentLayoutRect.contains(mac.window.convertFromScreen(frame))
  }
  mac.open(.settings)
  mac.window.setContentSize(NSSize(width: 900, height: 560))
  check(!wait(1, until: isSeen), "ya se veía: esta ventana no prueba nada")
  let toUninstall = Destination(section: .settings, showsUninstall: true)
  mac.open(toUninstall)
  check(wait(until: isSeen), "no se llega al botón")
  let parts = walk(mac.window.contentView!).compactMap { $0 as? NSSegmentedControl }.first!
  parts.selectedSegment = 1
  _ = parts.sendAction(parts.action, to: parts.target)
  check(wait { button("Desinstalar…", in: mac.window) == nil }, "no pasó a «Sandbox»")
  mac.open(toUninstall)
  check(wait(until: isSeen), "no se llega al botón desde «Sandbox»")

  // Con la ventana cerrada, que es lo más común.
  mac.pick(.overview)
  mac.close()
  mac.open(toUninstall)
  check(wait(until: isSeen), "no se llega al botón con la ventana cerrada")
  mac.close()
}

/// «Instalar…» abre la Terminal, donde sudo acepta la huella. Quien no es administrador sigue con el cuadro de macOS, que recibe
/// la contraseña de otra persona.
func testUpdate() {
  turnOnReader()
  let mac = Stage(), place = Place(testRoot: folder), version = "9999.0.0"
  let stage = WaitStage(place) { _ in fatalError("No hay nada compilado: no se llega a pedir la contraseña") }
  let found = try! JSONSerialization.data(withJSONObject: ["version": version, "summary": "x"])
  try! found.write(to: URL(fileURLWithPath: place.data + "/update.json"))
  stage.monitor.refresh()
  let question = [
    "Instalar mac-code-guard 9999.0.0",
    "Se abrirá la Terminal: ahí se descarga la versión publicada, se compila y se instala. Te pedirá la contraseña, o la huella si la activaste para sudo.",
    "Abrir la Terminal", "Cancelar",
  ]
  let refusal = ["No se puede actualizar", "Hay una alerta sin resolver. Atiéndela antes de instalar una versión nueva."]
  func press(line: UInt = #line) {
    check(
      wait { button("Instalar…", in: stage.window)?.isAccessibilityEnabled?() == true },
      "no se puede pulsar: \(stage.said)", line: line)
    _ = button("Instalar…", in: stage.window)?.accessibilityPerformPress?()
  }
  func boxes(_ expected: [[String]], _ step: String, line: UInt = #line) {
    check(stage.boxes == expected, "\(step): \(stage.boxes)", line: line)
  }

  // Una pregunta aunque se pulse dos veces, y cancelar no abre nada.
  press()
  stage.updates.install(version)
  boxes([question], "dos clics")
  stage.answer(false)
  check(stage.opened.isEmpty, "canceló y abrió \(stage.opened)")

  // Al aceptar se abre una sola vez, el archivo instalado, y la ventana dice dónde sigue.
  press()
  stage.answer(true)
  stage.updates.install(version)
  boxes([question, question], "mientras se abre")
  check(stage.opened == [place.code + "/install/update.command"], "\(stage.opened)")
  stage.terminalOpens(true)
  let note = "Se abrió la Terminal: sigue ahí. Si la cerraste, puedes empezar otra vez."
  check(wait { stage.said.contains(note) }, "no dice dónde sigue: \(stage.said)")

  // Si no se pudo, queda el comando para copiarlo.
  press()
  stage.answer(true)
  stage.terminalOpens(false)
  let command = "zsh \"\(place.code)/install/update.command\""
  check(
    stage.boxes.last == ["No se pudo abrir la Terminal", "Ábrela tú y pega esto:\n\n\(command)", "Copiar", "Cerrar"],
    "\(stage.boxes.last ?? [])")
  stage.answer(true)
  check(stage.copied == [command], "\(stage.copied)")
  check(wait { !stage.said.contains(note) }, "dice que se abrió: \(stage.said)")

  // Sin ser administrador: el cuadro de siempre, y no la Terminal. Aquí no hay un clon, así que no pasa de ahí.
  stage.isAdministrator = false
  press()
  check(
    stage.boxes.last == [
      question[0],
      "Se descargará la versión publicada, se compilará y se instalará en tu Mac. macOS pedirá la contraseña de un administrador.",
      "Instalar", "Cancelar",
    ], "\(stage.boxes.last ?? [])")
  stage.answer(true)
  check(wait { stage.said.contains("No se sabe dónde está el clon.") }, "no preparó: \(stage.said)")
  check(stage.opened.count == 2, "abrió la Terminal: \(stage.opened)")
  stage.isAdministrator = true

  // La alerta aparece con la pregunta a la vista.
  press()
  mac.keepOpen(1, reviewed: false, ["level": "alerta"])
  stage.monitor.refresh()
  check(wait { stage.monitor.hasUnresolvedAlert }, "no se vio la alerta")
  let before = stage.boxes
  stage.answer(true)
  boxes(before + [refusal], "con una alerta nueva")
  press()
  boxes(before + [refusal, refusal], "con la alerta de antes")
  check(stage.opened.count == 2, "abrió la Terminal con una alerta: \(stage.opened)")

  // En «Estado» está el mismo botón.
  mac.open(.overview)
  check(wait { spoken(mac.window.contentView).contains("Puedes instalarla desde aquí.") }, "no está en «Estado»")
  mac.close()
}

/// Terminar la instalación desde «Estado», con lo que contestaría `--finish-install`.
func testFinishInstall() {
  turnOnReader()
  let stage = Stage(), place = Place(testRoot: folder), name = "Terminar la instalación"
  // Espera a que la prueba le diga con qué código salir, y anota cada vez que lo llaman. Lo demás que pide la app no importa.
  let program = """
    #!/bin/zsh -f
    [[ "$*" == --finish-install ]] || exit 1
    print -r -- "$*" >> \(folder)/called
    while [[ ! -e \(folder)/answer ]]; do sleep 0.05; done
    code=$(<\(folder)/answer)
    rm \(folder)/answer
    exit $code

    """
  try! Data(program.utf8).write(to: URL(fileURLWithPath: place.code + "/mac-code-guard.zsh"))
  func answer(_ code: Int) { try! Data("\(code)".utf8).write(to: URL(fileURLWithPath: folder + "/answer"), options: .atomic) }
  func calls() -> [String] {
    let text = FileManager.default.contents(atPath: folder + "/called").map { String(decoding: $0, as: UTF8.self) } ?? ""
    return text.split(separator: "\n").map(String.init)
  }
  func said() -> String { spoken(stage.window.contentView) }
  func isThere(_ name: String, enabled: Bool) -> Bool {
    button(name, in: stage.window).map { $0.isAccessibilityEnabled?() == enabled } ?? false
  }
  func press() { _ = button(name, in: stage.window)?.accessibilityPerformPress?() }

  // Con un aviso por confirmar no hay botón: dice cuántos faltan y qué hacer con ellos.
  stage.review("setup")
  stage.keepOpen(1, reviewed: false)
  stage.read()
  stage.open(.overview)
  check(wait { said().contains("Falta que confirmes 1 aviso.") }, "no dice qué falta: \(said())")
  check(button("Ver en el registro: Algo número 1", in: stage.window) != nil, "sin «Ver»: \(said())")
  check(button(name, in: stage.window) == nil, "se puede terminar con un aviso sin confirmar")

  // El aviso se marca en «Registro»: el botón sale ahí mismo, sin que la persona tenga que saber a dónde volver.
  stage.open(.log, "e1")
  stage.read()
  check(!wait(0.5) { button(name, in: stage.window) != nil }, "en «Registro», con un aviso sin confirmar")
  stage.keepOpen(1, reviewed: true)
  stage.read()
  check(wait { isThere(name, enabled: true) }, "sin el botón en «Registro»: \(said())")

  // También en «Estado». Un segundo clic no lo pide dos veces.
  stage.pick(.overview)
  check(wait { isThere(name, enabled: true) }, "sin el botón: \(said())")
  press()
  stage.monitor.finishInstall { _ in check(false, "contestó el segundo") }
  check(wait { isThere("Terminando…", enabled: false) }, "no dice que está en eso: \(said())")
  check(wait { calls() == ["--finish-install"] }, "\(calls())")

  // Si no se pudo, el botón vuelve.
  answer(5)
  check(wait { isThere(name, enabled: true) }, "no volvió: \(said())")

  // Terminó, pero el estado todavía no lo dice: el botón no vuelve a ofrecer lo que ya se hizo.
  press()
  answer(0)
  check(wait { calls().count == 2 && !FileManager.default.fileExists(atPath: folder + "/answer") }, "\(calls())")
  check(!wait(0.5) { isThere(name, enabled: true) }, "ofrece terminar otra vez")
  stage.review()
  stage.read()
  check(wait { said().contains("Todo limpio") && !said().contains("Terminando…") }, "sigue sin terminar: \(said())")
  check(!stage.monitor.isFinishing, "sigue terminando")
  stage.close()
}

func testWaitIsChosen() {
  turnOnReader()
  let place = Place(testRoot: folder), file = place.code + "/etc/wait-days", home = place.home
  func write(_ path: String, _ text: String) { try! Data(text.utf8).write(to: URL(fileURLWithPath: path)) }
  var sent = 0, answer = ScriptAnswer(errorNumber: -128)
  let password = DispatchSemaphore(value: 0)  // hasta que la persona contesta el cuadro de macOS
  let stage = WaitStage(place) { _ in
    sent += 1
    password.wait()
    return answer
  }
  let seven = "7 días (recomendado)", saved = ScriptAnswer(text: "\n0")
  stage.shows(seven, "sin elegir nunca")
  check(stage.choices == ["1 día", "3 días", seven, "14 días", "30 días"], "\(stage.choices)")
  for text in [
    "Versiones nuevas de los paquetes", "Esperar antes de instalarlas", waitDetail(Wait()),
    "Cuánto esperar antes de instalar una versión nueva",
  ] { check(wait { stage.said.contains(text) }, "no dice «\(text)»: \(stage.said)") }

  // Elegir no cambia nada hasta confirmar. El mismo número no pregunta.
  stage.choose(seven)
  check(stage.boxes.isEmpty, "\(stage.boxes)")
  stage.choose("3 días")
  check(stage.boxes == [[
    "¿Esperar 3 días en lugar de 7 días?", WaitChange(was: 7, days: 3).question.text, "Esperar 3 días", "Cancelar",
  ]], "\(stage.boxes)")
  stage.shows(seven, "detrás del cuadro")
  stage.answer(false)
  stage.shows(seven, "al cancelar")
  check(sent == 0, "pidió la contraseña sin confirmar")

  // Mientras está el cuadro de macOS no se puede usar. Cancelarlo no es un problema.
  stage.choose("3 días")
  stage.answer(true)
  stage.shows(seven, "con el cuadro de la contraseña", isEnabled: false)
  password.signal()
  stage.shows(seven, "sin la contraseña")
  check([sent, stage.boxes.count] == [1, 2], "\(sent) veces, \(stage.boxes)")

  answer = ScriptAnswer(text: "No se cambió nada: falta algo.\n\n3")
  stage.choose("3 días")
  stage.answer(true)
  password.signal()
  check(wait { stage.boxes.count == 4 }, "no dijo por qué")
  check(stage.boxes[3] == ["No se cambió nada", "No se cambió nada: falta algo."], "\(stage.boxes[3])")
  stage.shows(seven, "si el programa falla")
  check(!FileManager.default.fileExists(atPath: home + "/.npmrc"), "cambió los archivos")

  // Se guardó, y un archivo no se entiende.
  let pnpm = home + "/Library/Preferences/pnpm"
  try! FileManager.default.createDirectory(atPath: pnpm, withIntermediateDirectories: true)
  write(pnpm + "/config.yaml", "{minimumReleaseAge: 10080}\n")
  answer = saved
  stage.choose("30 días")
  check(stage.boxes.last?.first == "¿Esperar 30 días en lugar de 7 días?", "\(stage.boxes)")
  stage.answer(true)
  write(file, "30\n")  // lo que hace el programa de administrador
  password.signal()
  check(wait { stage.boxes.count == 6 }, "no dijo lo que falta")
  let box = stage.boxes[5]
  check(box[0] == "Se guardó el número, pero falta algo por hacer" && box.suffix(2) == ["Copiar", "Cerrar"], "\(box)")
  check(box[1].contains("config.yaml: no se entiende") && box[1].contains("Ponle a mano «minimumReleaseAge: 43200»"), box[1])
  stage.shows("30 días", "con un archivo sin cambiar")
  check(stage.copied.isEmpty, "copió sin que se lo pidieran")
  stage.answer(true)
  check(stage.copied == [box[1].replacingOccurrences(of: "\n\n", with: "\n")], "\(stage.copied)")

  // Dañado: ninguno sale como elegido, y elegir cualquiera lo repara.
  write(file, "nada\n")
  stage.monitor.refresh()
  stage.shows("Elige un número", "dañado")
  check(wait { stage.said.contains(waitDetail(Wait(days: nil))) }, "no dice que está dañado: \(stage.said)")
  try! FileManager.default.removeItem(atPath: pnpm + "/config.yaml")
  stage.choose(seven)
  check(stage.boxes.last?.first == "¿Esperar 7 días?", "\(stage.boxes)")
  stage.shows("Elige un número", "dañado, detrás del cuadro")
  stage.answer(true)
  write(file, "7\n")
  password.signal()
  stage.shows(seven, "reparado")
  check(stage.choices.count == 5 && stage.boxes.count == 7, "\(stage.choices), \(stage.boxes)")
}

/// La app de prueba nunca corre un programa como administrador: sería el instalado de verdad.
func testTestAppChangesNothing() {
  // Antes que nada, con uno que no hace nada. Si lo corriera, aquí termina la prueba.
  check(runScript("return 1").text?.hasPrefix("La app de prueba") == true, "corre AppleScript")
  let place = Place(testRoot: folder), stage = WaitStage(place, script: runScript)
  stage.choose("3 días")
  stage.answer(true)
  check(wait { stage.boxes.count == 2 }, "no dijo nada")
  check(stage.boxes[1] == ["No se cambió nada", "La app de prueba no cambia nada."], "\(stage.boxes[1])")
  stage.shows("7 días (recomendado)", "en la app de prueba")
  check(place.waitDays == 7 && !FileManager.default.fileExists(atPath: place.home + "/.npmrc"), "cambió algo")
}

// --- Los proyectos ---

/// «Proyectos», con cada cosa que puede pasar con la lista. Al pulsar «Quitar», la app de prueba no cambia nada.
func testProjectsAreShown() {
  turnOnReader()
  let place = Place(testRoot: folder), file = place.data + "/projects.json", stage = Stage()
  func write(_ text: String) { try! Data(text.utf8).write(to: URL(fileURLWithPath: file)) }
  func entry(_ path: String, _ ago: Double) -> (String, [String: Any]) {
    (path, ["ino": 1, "born": 1, "digest": "", "seals": [String](), "at": Int(Date().timeIntervalSince1970 - ago)])
  }
  func trust(_ entries: (String, [String: Any])...) {
    let list: [String: Any] = ["version": 1, "projects": Dictionary(uniqueKeysWithValues: entries)]
    write(String(decoding: try! JSONSerialization.data(withJSONObject: list), as: UTF8.self))
  }
  func says(_ parts: [String], not others: [String] = [], _ step: String, in window: NSWindow, line: UInt = #line) {
    func said() -> String { spoken(window.contentView) }
    check(
      wait { parts.allSatisfy(said().contains) && !others.contains(where: said().contains) }, "\(step) dice: \(said())",
      line: line)
  }
  let above = "Confiaste en estos proyectos al instalar. Si en uno aparece algo nuevo que corre código o cambia tus "
    + "protecciones, npm-guard te pregunta otra vez."
  let below = "Si quitas uno, npm-guard te pregunta la próxima vez que instales ahí. No borra nada del proyecto. Para sumar "
    + "uno, instala en él desde tu Terminal: así ves primero lo que trae."
  let empty = "Todavía no has confiado en ningún proyecto.", unread = "La lista no se pudo leer"

  // Se pide al elegir la parte, y otra vez cada vez que se entra.
  stage.open(.watch)
  check(!wait(0.5) { stage.monitor.projects != nil }, "leyó la lista sin que hiciera falta")
  let parts = walk(stage.window.contentView!).compactMap { $0 as? NSSegmentedControl }.first!
  let names = WatchPart.allCases.map(\.name)
  check((0..<parts.segmentCount).map { parts.label(forSegment: $0) } == names, "\(parts)")
  parts.selectedSegment = names.firstIndex(of: WatchPart.projects.name)!
  parts.sendAction(parts.action, to: parts.target)
  says([above, empty, below], not: [unread], "sin ninguno", in: stage.window)
  trust(entry(place.home + "/proyectos/mi-tienda", 0), entry("/x/api\u{202e}", 400 * 86400))
  mkdir(place.home + "/proyectos", 0o700)
  mkdir(place.home + "/proyectos/mi-tienda", 0o700)
  stage.pick(.settings)
  stage.pick(.watch)
  says(
    [above, below, "mi-tienda, ~/proyectos/mi-tienda, confiaste hoy ", "api?, /x/api?, Esa carpeta ya no existe"],
    not: [empty, unread], "con dos", in: stage.window)
  write("{")
  stage.pick(.settings)
  stage.pick(.watch)
  says(
    [unread, "npm-guard va a preguntar en todos tus proyectos.", "Intentar otra vez"], not: [empty], "dañada",
    in: stage.window)
  stage.close()

  // Sola, para ver qué contesta sin que salga un cuadro.
  trust(entry(place.home + "/proyectos/mi-tienda", 0), entry("/x/api", 60))
  let before = try! Data(contentsOf: URL(fileURLWithPath: file))
  var boxes: [[String]] = []
  let actions = ProjectActions(stage.monitor) { boxes.append([$0, $1]) }
  let window = NSWindow(
    contentRect: NSRect(x: 0, y: 0, width: 700, height: 500), styleMask: [], backing: .buffered, defer: true)
  window.contentView = NSHostingView(
    rootView: Form { ProjectsView(monitor: stage.monitor, actions: actions) }.formStyle(.grouped))
  stage.monitor.loadProjects()
  says(["mi-tienda", "api"], "sola", in: window)
  func button(_ name: String) -> NSObject? {
    elements(window.contentView).first {
      ask($0, "accessibilityRole") as? String == "AXButton" && ask($0, "accessibilityLabel") as? String == name
    }
  }
  check(
    wait { button("Quitar mi-tienda") != nil && button("Quitar api") != nil },
    "faltan botones: \(spoken(window.contentView))")
  func press(_ name: String) { _ = (button(name) as AnyObject?)?.accessibilityPerformPress?() }
  func canPress(_ name: String) -> Bool { (button(name) as AnyObject?)?.isAccessibilityEnabled?() == true }
  check(wait { canPress("Quitar api") }, "no se puede quitar")
  press("Quitar api")
  check(wait { !boxes.isEmpty }, "no contestó")
  check(boxes == [["No se quitó el proyecto", "La app de prueba no cambia nada."]], "\(boxes)")
  check(try! Data(contentsOf: URL(fileURLWithPath: file)) == before, "la app de prueba cambió la lista")
  says(["mi-tienda", "api"], "después de quitar", in: window)

  // Al cambiar la lista, otro proyecto queda en el mismo lugar: el segundo clic de un doble clic no lo quita.
  var changed = Date.distantFuture, rests: [TimeInterval] = []
  let watching = [
    stage.monitor.$projects.dropFirst().sink { _ in changed = Date() },
    actions.$isBusy.dropFirst().sink { if !$0 { rests.append(Date().timeIntervalSince(changed)) } },
  ]
  func hasRested(_ step: String, line: UInt = #line) {
    check(wait(5) { !rests.isEmpty }, "\(step): los botones no se apagaron", line: line)
    check(rests.count == 1 && rests[0] >= NSEvent.doubleClickInterval - 0.01, "\(step): volvieron en \(rests)", line: line)
    check(wait { canPress("Quitar mi-tienda") && canPress("Quitar api") }, "\(step): no se pueden usar", line: line)
    rests = []
  }
  _ = wait(NSEvent.doubleClickInterval + 0.2) { false }  // lo de antes
  rests = []
  // Más de una vez, por si esta Mac está tan ocupada que no se ve cuando se apagan.
  check((0..<5).contains { _ in
    changed = Date()
    rests = []
    press("Quitar mi-tienda")
    return wait(NSEvent.doubleClickInterval) { !canPress("Quitar mi-tienda") && !canPress("Quitar api") }
  }, "se puede quitar otro enseguida")
  hasRested("al quitar")
  write("{")
  stage.monitor.loadProjects()
  check(wait { canPress("Intentar otra vez") }, "no se puede intentar otra vez")
  trust(entry(place.home + "/proyectos/mi-tienda", 0), entry("/x/api", 60))
  press("Intentar otra vez")
  hasRested("al intentar otra vez")
  withExtendedLifetime(watching) {}
}

// --- Las listas ---

/// «Listas»: si releer las listas falla después de haberlas mostrado, el aviso va arriba de lo que ya se sabía.
func testListsWarning() {
  turnOnReader()
  let place = Place(testRoot: folder)
  let monitor = Monitor(place: place)
  let actions = ListsActions(monitor)
  let window = NSWindow(
    contentRect: NSRect(x: 0, y: 0, width: 700, height: 900), styleMask: [], backing: .buffered, defer: true)
  window.contentView = NSHostingView(
    rootView: Form { ListsView(monitor: monitor, actions: actions) }.formStyle(.grouped))
  func said() -> String { spoken(window.contentView) }
  monitor.loadLists()
  check(wait { monitor.lists != nil && said().contains("Dominios de malware") }, "sin listas: \(said())")
  check(!said().contains("No se pudieron leer las listas"), "avisó sin fallar: \(said())")
  try! FileManager.default.removeItem(atPath: place.code + "/lib/lists_info.py")
  monitor.loadLists()
  check(wait { monitor.listsProblem != nil }, "no dijo que no pudo leer")
  check(wait { said().contains("No se pudieron leer las listas otra vez") }, "sin aviso arriba: \(said())")
  check(said().contains("Dominios de malware"), "se perdió lo que ya sabía: \(said())")
}

let groups = [
  "few": { arrive(40) }, "some": { arrive(300) }, "many": { arrive(1200) }, "person": testNobodyIsTakenBack,
  "scroll": testScrollingLetsGo, "drawn": testEveryDrawnRowIsUpdated, "years": testDatesAreWhole,
  "ended": testEndedAlertInOneRow, "behind": testListBehindTheLog,
  "choose": testWaitIsChosen, "nochange": testTestAppChangesNothing,
  "projects": testProjectsAreShown,
  "whole": testLogComesBackWhole,
  "recommend": testRecommendations, "browsers": testBrowsers, "watchcard": testBrowserWatchCard,
  "watchrow": testBrowserWatchRow, "tight": testTightWindow,
  "npmswitch": testNpmGuardSwitch, "uninstall": testUninstall, "update": testUpdate, "finish": testFinishInstall,
  "reads": testReadsOnlyInTheLog,
  "stops": testStopLeavesCleanEvent, "listswarning": testListsWarning,
]

guard CommandLine.arguments.count > 1, let group = groups[CommandLine.arguments[1]] else {
  print(groups.keys.sorted().joined(separator: "\n"))
  exit(2)
}
group()
