// La sección «Repositorios»: el estado del sandbox y lo que se sabe de cada análisis. Solo Foundation, para probarlo
// sin pantalla. Lo que viene de un archivo o de la Terminal se trata como dato ajeno: con límites y sin evaluarlo.

import Foundation

let maxRepos = 4 << 20  // los últimos 50 informes, sin código

/// Los motores del sandbox, en el orden en que se intentan (sección 5.2 del diseño). Apple container primero;
/// luego Colima, Podman (muy pronto), los de Docker y OrbStack.
enum SandboxEngine: String, CaseIterable {
  case appleContainer, colima, podman, dockerSandboxes, dockerDesktop, orbStack

  var name: String {
    switch self {
    case .appleContainer: return "Apple container"
    case .colima: return "Colima"
    case .dockerSandboxes: return "Docker Sandboxes"
    case .podman: return "Podman"
    case .orbStack: return "OrbStack"
    case .dockerDesktop: return "Docker Desktop"
    }
  }

  /// Si instala las dependencias dentro de la máquina, o solo lee el repositorio (5.2).
  var installs: Bool {
    switch self {
    case .orbStack, .dockerDesktop: return false
    default: return true
    }
  }
}

struct SandboxEngineStatus: Equatable {
  var engine: SandboxEngine
  var installed: Bool
  var version: String
  var usable: Bool
  var imageReady: Bool
}

struct AgentStatus: Equatable {
  var id: String
  var name: String
  var installed: Bool
  var enabled: Bool
  var needsApproval: Bool
}

/// Lo que se sabe del sandbox. Sin motor, `engine` es nil y las opciones quedan apagadas.
struct SandboxState: Equatable {
  var engines: [SandboxEngineStatus]
  var chosen: SandboxEngine?
  var imageReady: Bool
  var clonePrompt: Bool
  var owners: [String]
  var agents: [AgentStatus]

  init(engines: [SandboxEngineStatus] = [], chosen: SandboxEngine? = nil, imageReady: Bool = false,
       clonePrompt: Bool = false, owners: [String] = [], agents: [AgentStatus] = []) {
    (self.engines, self.chosen, self.imageReady, self.clonePrompt, self.owners, self.agents) =
      (engines, chosen, imageReady, clonePrompt, owners, agents)
  }

  var engine: SandboxEngine? { chosen }

  /// Si el motor elegido instala las dependencias, o solo lee.
  var installs: Bool { engine?.installs ?? false }

  var status: SandboxEngineStatus? { engines.first { $0.engine == engine } }

  var needsImage: Bool { engine != nil && !imageReady }

  static let none = SandboxState()
}

/// Lee lo que devuelve `sandbox_info.py state` (o `prepare`). nil si no tiene la forma esperada.
func parseSandboxState(_ data: Data) -> SandboxState? {
  guard let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
        (root["v"] as? Int) == 1,
        let rows = root["engines"] as? [[String: Any]] else { return nil }
  var engines: [SandboxEngineStatus] = []
  for row in rows {
    guard let id = row["id"] as? String, let engine = SandboxEngine(rawValue: id) else { continue }
    let version = oneLine(visible((row["version"] as? String) ?? ""), 40)
    engines.append(SandboxEngineStatus(
      engine: engine, installed: row["installed"] as? Bool == true, version: version,
      usable: row["usable"] as? Bool == true, imageReady: row["imageReady"] as? Bool == true))
  }
  let chosen = (root["chosen"] as? String).flatMap { SandboxEngine(rawValue: $0) }
  let clonePrompt = root["clonePrompt"] as? Bool == true
  let owners = (root["owners"] as? [String] ?? []).prefix(1000)
    .map { cleanRepoText($0, limit: 300).lowercased() }.filter { !$0.isEmpty }
  var agents: [AgentStatus] = []
  for raw in (root["agents"] as? [[String: Any]] ?? []).prefix(20) {
    guard let id = raw["id"] as? String, !id.isEmpty else { continue }
    agents.append(AgentStatus(
      id: oneLine(visible(id), 40), name: cleanRepoText(raw["name"], limit: 80), installed: raw["installed"] as? Bool == true,
      enabled: raw["enabled"] as? Bool == true, needsApproval: raw["needsApproval"] as? Bool == true))
  }
  guard chosen == nil || engines.contains(where: { $0.engine == chosen && $0.usable }) else {
    return SandboxState(engines: engines, chosen: nil, imageReady: false, clonePrompt: clonePrompt, owners: owners,
                        agents: agents)
  }
  return SandboxState(engines: engines, chosen: chosen, imageReady: root["imageReady"] as? Bool == true && chosen != nil,
                      clonePrompt: clonePrompt, owners: owners, agents: agents)
}

/// La conclusión de un análisis, como `findings.py` la calcula: «no», «review» o «nothing».
enum RepoConclusion: String, Equatable {
  case nothing, review, no

  /// Lo que dice arriba del informe, con el color que le toca (CODES en findings.py).
  var title: String {
    switch self {
    case .nothing: return "No se encontró nada sospechoso"
    case .review: return "Revisa antes"
    case .no: return "No lo clones"
    }
  }

  var level: Level {
    switch self {
    case .nothing: return .limpio
    case .review: return .aviso
    case .no: return .alerta
    }
  }
}

/// Los grupos de hallazgos del informe, del más grave al menos.
enum RepoLevel: String, Equatable {
  case alerta, aviso, noRevisado = "no_revisado", info, solo, otro

  init(json: String) { self = RepoLevel(rawValue: json) ?? .otro }

  var heading: String {
    switch self {
    case .alerta: return "ALERTAS"
    case .aviso: return "AVISOS"
    case .noRevisado: return "SIN REVISAR"
    case .info: return "INFORMACIÓN"
    case .solo: return "SE EJECUTA SOLO"
    case .otro: return "OTROS"
    }
  }

  var rank: Int {
    switch self {
    case .alerta: return 0
    case .aviso: return 1
    case .noRevisado: return 2
    case .info: return 3
    case .solo: return 4
    case .otro: return 5
    }
  }

  /// El color de la ventana, con el mismo nombre que usa el resto de la app.
  var toneName: String { self == .alerta ? "red" : self == .aviso || self == .noRevisado ? "orange" : "gray" }
}

func cleanRepoText(_ value: Any?, limit: Int = maxText) -> String {
  guard let text = value as? String else { return "" }
  return oneLine(visible(text), limit)
}

/// Un hallazgo del informe. `where` es el archivo y línea, o «Instalación» para lo que pasó al instalar.
struct RepoFinding: Equatable {
  var level: RepoLevel
  var code: String
  var title: String
  var detail: String
  var action: String
  var what: String
  var place: String
  var also: String
  var fragment: String
  var link: String
  var domain: String = ""

  /// Solo se abre una dirección de OSV, armada por el guard; otra cosa no.
  var safeLink: URL? {
    guard link.hasPrefix("https://osv.dev/vulnerability/"),
          !link.contains(where: { $0.isWhitespace }),
          let url = URL(string: link) else { return nil }
    return url
  }

  /// URLVoid solo se abre para un dominio público con forma de dominio, nunca para una IP ni para texto raro.
  var urlvoidLink: URL? {
    guard !domain.isEmpty, domain.count <= 253, !domain.contains(where: { $0.isWhitespace || $0 == "/" }),
          domain.allSatisfy({ $0.isLetter && $0.isASCII || $0.isNumber && $0.isASCII || $0 == "." || $0 == "-" }),
          let url = URL(string: "https://www.urlvoid.com/scan/\(domain)/") else { return nil }
    return url
  }
}

/// Lo que queda de un análisis, como se guarda en «Repositorios»: sin el código, solo hallazgos y fragmentos (7.1).
struct RepoReport: Equatable, Identifiable {
  var id: String
  var address: String
  var branch: String
  var commit: String
  var conclusion: RepoConclusion
  var findings: [RepoFinding]
  var phases: [String: Bool]  // fetch, read, packages e install
  var installed: Bool
  var missing: [String]
  var unchecked: [String]
  var checkedCount: Int
  var totalCount: Int
  var candidates: [String]
  var text: String
  var checked: Date?

  var shortCommit: String {
    let hex = commit.prefix(40)
    guard commit.count >= 40, hex.allSatisfy({ $0.isHexDigit }) else { return "" }
    return String(commit.prefix(7))
  }

  /// Los pasos de arriba, en orden, con lo que dice cada uno.
  var steps: [(name: String, detail: String, done: Bool)] {
    var rows: [(String, String, Bool)] = []
    let read = phases["read"] == true, packages = phases["packages"] == true
    rows.append(("Código leído", read ? "Sí" : "No se terminó de leer", read))
    rows.append(("Paquetes en OSV", totalCount > 0 ? "\(checkedCount) de \(totalCount) revisados" : "Sin paquetes",
                 packages))
    if installed {
      rows.append(("Dependencias", "Solo en el sandbox", true))
    } else {
      rows.append(("Dependencias", "No se instalaron", missing.isEmpty))
    }
    return rows
  }

  var findingsByLevel: [(level: RepoLevel, findings: [RepoFinding])] {
    let groups = Dictionary(grouping: findings, by: { $0.level })
    return groups.keys.sorted { $0.rank < $1.rank }.map { ($0, groups[$0] ?? []) }
  }
}

func parseRepoReport(_ value: Any) -> RepoReport? {
  guard let row = value as? [String: Any], (row["v"] as? Int) == 1,
        let id = row["id"] as? String, !id.isEmpty,
        let conclusion = (row["conclusion"] as? String).flatMap(RepoConclusion.init(rawValue:)) else { return nil }
  let address = cleanRepoText(row["address"], limit: 500)
  guard !address.isEmpty else { return nil }
  var findings: [RepoFinding] = []
  for raw in (row["findings"] as? [[String: Any]] ?? []).prefix(400) {
    let level = RepoLevel(json: (raw["level"] as? String) ?? "")
    let title = cleanRepoText(raw["title"], limit: 500)
    guard !title.isEmpty else { continue }
    findings.append(RepoFinding(
      level: level, code: cleanRepoText(raw["code"], limit: 80), title: title,
      detail: cleanRepoText(raw["detail"], limit: maxText), action: cleanRepoText(raw["action"], limit: maxText),
      what: cleanRepoText(raw["what"], limit: 500), place: cleanRepoText(raw["place"], limit: 500),
      also: cleanRepoText(raw["also"], limit: 500), fragment: cleanRepoText(raw["fragment"], limit: maxText),
      link: cleanRepoText(raw["link"], limit: 300), domain: cleanRepoText(raw["domain"], limit: 253)))
  }
  var phases: [String: Bool] = [:]
  if let raw = row["phases"] as? [String: Any] {
    for name in ["fetch", "read", "packages", "install"] {
      phases[name] = raw[name] as? Bool == true
    }
  }
  let coverage = row["coverage"] as? [Int] ?? []
  let checkedCount = coverage.count == 2 ? max(0, coverage[0]) : 0
  let totalCount = coverage.count == 2 ? max(0, coverage[1]) : 0
  let checked = parseTime(cleanRepoText(row["checked"], limit: 60))
  return RepoReport(
    id: oneLine(visible(id), 80), address: address, branch: cleanRepoText(row["branch"], limit: 300),
    commit: cleanRepoText(row["commit"], limit: 100), conclusion: conclusion, findings: findings,
    phases: phases, installed: row["installed"] as? Bool == true,
    missing: (row["missing"] as? [String] ?? []).prefix(100).map { cleanRepoText($0, limit: 500) }.filter { !$0.isEmpty },
    unchecked: (row["unchecked"] as? [String] ?? []).prefix(100).map { cleanRepoText($0, limit: 500) }.filter { !$0.isEmpty },
    checkedCount: checkedCount, totalCount: totalCount,
    candidates: (row["candidates"] as? [String] ?? []).prefix(100).map { cleanRepoText($0, limit: 300) }.filter { !$0.isEmpty },
    text: (row["text"] as? String).map { String(visible($0).prefix(200_000)) } ?? "", checked: checked)
}

/// Los últimos 50 informes guardados en `repositories.json`. Un archivo dañado es una lista vacía.
func parseRepos(_ data: Data) -> [RepoReport] {
  guard let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
        (root["v"] as? Int) == 1, let rows = root["reports"] as? [Any] else { return [] }
  let parsed = rows.compactMap(parseRepoReport).sorted { ($0.checked ?? .distantPast) > ($1.checked ?? .distantPast) }
  return Array(parsed.prefix(50))
}

/// El resumen de un informe para la lista de «Análisis anteriores».
func repoSummary(_ report: RepoReport) -> String {
  let counts = report.findings.reduce(into: [RepoLevel: Int]()) { $0[$1.level, default: 0] += 1 }
  let parts = [RepoLevel.alerta, .aviso, .noRevisado, .info, .solo].compactMap { level -> String? in
    guard let number = counts[level], number > 0 else { return nil }
    let one = level == .alerta ? "alerta" : level == .aviso ? "aviso" : level == .noRevisado ? "sin revisar"
      : level == .info ? "de información" : "habitual"
    let many = level == .alerta ? "alertas" : level == .aviso ? "avisos" : one
    return "\(number) \(number == 1 ? one : many)"
  }
  return parts.isEmpty ? "Sin hallazgos" : parts.joined(separator: " y ")
}
