// «Protecciones»: lo que se bloquea y se vigila, y lo que la persona agrega o quita. También los proyectos en que confía. Las
// vistas están en WatchView.swift y ProjectsView.swift.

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
