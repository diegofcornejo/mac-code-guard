// «Protecciones»: lo que se bloquea y se vigila, lo que la persona agrega o quita, los proyectos en que confía y las
// listas de dominios. Las vistas están en WatchView.swift, ProjectsView.swift y ListsView.swift.

import Foundation

struct WatchEntry: Codable, Equatable {
  let value: String
  let own: Bool  // la agregó la persona
}

/// Lo que imprime `mac-code-guard --list --json`.
struct WatchList: Codable, Equatable {
  var domains: [WatchEntry]
  var files: [WatchEntry]
  var traces: [String]
  var error: String?  // por qué no se puede leer lo de la persona. Lo del repositorio sí está

  /// Con la lista dañada, own-list.zsh no acepta cambios.
  var canChange: Bool { error == nil }
}

/// nil si el programa no la pudo mostrar.
func parseWatchList(_ outcome: Outcome) -> WatchList? {
  guard [0, 5].contains(outcome.code) else { return nil }
  return try? JSONDecoder().decode(WatchList.self, from: Data(outcome.output.utf8))
}

/// La ruta que dio el cuadro de elegir un archivo, con ~/ si está en la carpeta personal. macOS puede escribir las
/// tildes de otra forma que en `home`, y own_list.py compara bytes.
func fromHome(_ path: String, home: String) -> String {
  let start = URL(fileURLWithPath: home).path + "/", whole = URL(fileURLWithPath: path).path
  guard whole.utf8.starts(with: start.utf8) else { return path }
  return "~/" + String(decoding: whole.utf8.dropFirst(start.utf8.count), as: UTF8.self)
}

// --- «Proyectos» ---

/// Un proyecto en el que la persona confió al instalar.
struct TrustedProject: Codable, Equatable {
  let path: String
  let at: Date
  let gone: Bool?  // la carpeta ya no está. nil: no se sabe, porque lo que macOS protege no se mira
}

/// nil si la lista no se pudo leer. Es lo que imprime `npm-guard.py npm --projects --json`.
func parseProjects(_ outcome: Outcome) -> [TrustedProject]? {
  struct Answer: Decodable {
    let projects: [TrustedProject]
    let error: String?
  }
  let decoder = JSONDecoder()
  decoder.dateDecodingStrategy = .secondsSince1970
  guard outcome.code == 0, let answer = try? decoder.decode(Answer.self, from: Data(outcome.output.utf8)) else { return nil }
  return answer.error == nil ? answer.projects : nil
}

extension TrustedProject {
  /// La última carpeta de la ruta. Se busca por bytes: para Swift, una barra con una tilde encima es otra letra.
  var name: String {
    pathLine(path.utf8.split(separator: UInt8(ascii: "/")).last.map { String(decoding: $0, as: UTF8.self) } ?? path)
  }

  /// Dónde está, con ~/ si es en la carpeta personal. No usa URL, como `fromHome`: miraría si la carpeta existe, y macOS
  /// podría pedir un permiso.
  func place(home: String) -> String {
    let start = home + "/"
    guard path.utf8.starts(with: start.utf8) else { return pathLine(path) }
    return "~/" + pathLine(String(decoding: path.utf8.dropFirst(start.utf8.count), as: UTF8.self))
  }

  func detail(now: Date) -> String { gone == true ? "Esa carpeta ya no existe" : "confiaste " + dayOrTime(at, now: now) }
}

/// Una ruta que escribió otro, en una sola línea: un salto de línea se ve como «?». Ninguna pasa de 1024 letras.
private func pathLine(_ path: String) -> String {
  let letters = path.unicodeScalars.map { $0 == "\n" || $0 == "\t" ? "?" : $0 }
  return oneLine(visible(String(String.UnicodeScalarView(letters))), 1024)
}

// --- «Listas» ---

/// Las cinco listas de dominios, como las nombra lists_store.py, en el orden en que se muestran.
let listNames = ["known.txt", "pass_through.txt", "suffixes.txt", "shared_hosting.txt", "rdap.txt"]

/// Una de las cinco listas, como la describe `lists_info.py info`. Sin `count`: no se pudo leer, y no es que no tenga
/// entradas.
struct ListInfo: Equatable {
  var name: String
  var label: String
  var detail: String  // qué tiene
  var count: Int?
  var date: Date?  // el día del contenido de la lista
  var version: String?  // la de su fuente, si sale de una pública
  var updated: Date?  // cuándo se aplicó en esta Mac
  var source: String  // de dónde sale
}

/// Lo que dice `lists_info.py info`: las listas, lo que se sabe de las nuevas y los scripts de instalación permitidos.
struct ListsInfo: Equatable {
  var updated: Date?  // cuándo se aplicó una lista por última vez en esta Mac
  var checked: Date?  // cuándo se buscaron listas nuevas
  var available: [String]
  var lists: [ListInfo]
  var allowed: [String]  // los paquetes que pueden ejecutar scripts de instalación
  var allowedError: String?
}

/// nil si eso no es lo que imprime `lists_info.py info`.
func parseListsInfo(_ data: Data) -> ListsInfo? {
  guard let raw = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
    let entries = raw["lists"] as? [[String: Any]] else { return nil }
  func text(_ value: Any?) -> String? { (value as? String).map { visible(String($0.unicodeScalars.prefix(maxText))) } }
  func time(_ value: Any?) -> Date? { (value as? String).flatMap(parseTime) }
  func names(_ value: Any?) -> [String] {
    let given = ((value as? [Any]) ?? []).compactMap { $0 as? String }
    return listNames.filter(given.contains)
  }
  var lists: [ListInfo] = []
  for entry in entries {
    guard let name = text(entry["name"]), listNames.contains(name) else { continue }
    let count = entry["count"] as? Int
    lists.append(ListInfo(
      name: name, label: text(entry["label"]) ?? name, detail: text(entry["description"]) ?? "",
      count: count.flatMap { $0 >= 1 ? $0 : nil },
      date: (entry["date"] as? String).flatMap(parseDay), version: text(entry["version"]),
      updated: time(entry["updated"]), source: text(entry["source"]) ?? ""))
  }
  return ListsInfo(
    updated: time(raw["updated"]), checked: time(raw["checked"]), available: names(raw["available"]), lists: lists,
    allowed: ((raw["allowed"] as? [Any]) ?? []).compactMap { ($0 as? String).map { oneLine(visible($0), 214) } },
    allowedError: text(raw["allowedError"]).map { oneLine($0, 300) }.flatMap { $0.isEmpty ? nil : $0 })
}

/// Un resultado del buscador de dominios.
struct ListsMatch: Equatable {
  enum Kind: String { case exact, covered, server }

  var list: String  // en cuál de las cinco está
  var entry: String  // la entrada o la regla que lo nombra
  var kind: Kind  // la misma, la cubre, o es el servidor RDAP de su terminación
  var rdap: String?  // el servidor RDAP que le toca
}

/// Lo que dice `lists_info.py search`.
struct ListsSearch: Equatable {
  var query: String
  var matches: [ListsMatch]
}

/// nil si eso no es lo que imprime `lists_info.py search`.
func parseListsSearch(_ data: Data) -> ListsSearch? {
  guard let raw = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
    let rows = raw["matches"] as? [Any] else { return nil }
  func text(_ value: Any?) -> String? { (value as? String).map { oneLine(visible($0), 300) } }
  /// Solo se muestra un servidor como los de rdap.txt: una dirección https con su nombre.
  func server(_ value: Any?) -> String? {
    guard let found = text(value), found.utf8.allSatisfy({ $0 > 32 && $0 < 127 }),
      let link = URL(string: found), link.scheme == "https", let host = link.host, !host.isEmpty
    else { return nil }
    return found
  }
  let matches = rows.compactMap { row -> ListsMatch? in
    guard let row = row as? [String: Any], let name = text(row["list"]), listNames.contains(name),
      let entry = text(row["entry"]), let kind = (row["kind"] as? String).flatMap(ListsMatch.Kind.init(rawValue:))
    else { return nil }
    return ListsMatch(list: name, entry: entry, kind: kind, rdap: server(row["rdap"]))
  }
  return ListsSearch(query: text(raw["query"]) ?? "", matches: matches)
}

// --- Lo que la persona agrega o quita ---

struct ListChange: Equatable {
  enum Action: String { case add, remove }
  enum Kind: String { case domain, file }

  var action: Action
  var kind: Kind
  var value: String

  /// Como los recibe own-list.zsh.
  var words: [String] { [action.rawValue, kind.rawValue, value] }

  /// Lo que se confirma antes de que salga el cuadro de contraseña.
  var question: (title: String, text: String) {
    let password = " Si sigues, macOS puede pedirte la contraseña de tu Mac."  // la recuerda unos minutos
    switch (action, kind) {
    case (.add, .domain):
      return ("¿Bloquear \(value)?", "Tu Mac dejará de abrir \(value). No incluye sus subdominios." + password)
    case (.remove, .domain):
      return ("¿Dejar de bloquear \(value)?", "Tu Mac podrá abrir otra vez \(value)." + password)
    case (.add, .file):
      return ("¿Vigilar \(value)?", "mac-code-guard te avisará de cada cambio en \(value)." + password)
    case (.remove, .file):
      return ("¿Dejar de vigilar \(value)?", "mac-code-guard dejará de vigilar \(value)." + password)
    }
  }
}
