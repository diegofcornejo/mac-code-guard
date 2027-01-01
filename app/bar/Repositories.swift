// La sección «Repositorios»: el estado del sandbox y lo que se sabe de cada análisis. Solo Foundation, para probarlo
// sin pantalla. Lo que viene de un archivo o de la Terminal se trata como dato ajeno: con límites y sin evaluarlo.

import Foundation

let maxRepos = 4 << 20  // los últimos 50 informes, sin código
let sandboxLimit: Double = 10_800  // segundos: descargar el kernel de Apple container puede tardar

/// Los motores del sandbox, en el orden en que se intentan (sección 5.2 del diseño). Apple container primero;
/// luego Colima, y Podman muy pronto.
enum SandboxEngine: String, CaseIterable {
  case appleContainer, colima, podman

  var name: String {
    switch self {
    case .appleContainer: return "Apple container"
    case .colima: return "Colima"
    case .podman: return "Podman"
    }
  }

  /// Si instala las dependencias dentro de la máquina, o solo lee el repositorio (5.2).
  var installs: Bool { true }
}

struct SandboxEngineStatus: Equatable {
  var engine: SandboxEngine
  var installed: Bool
  var version: String
  var usable: Bool
  var running: Bool
  var imageReady: Bool
}

/// Lo que falta para analizar: qué es, qué pasa, el botón que lo resuelve y lo que dice mientras tanto.
struct SandboxPending {
  var name, detail, button, progress: String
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

  /// Apple container no se enciende al arrancar la Mac. Apagado, no contesta si la imagen está: no se dice que falta.
  var isStopped: Bool { status.map { !$0.running } ?? false }

  var needsImage: Bool { engine != nil && !isStopped && !imageReady }

  var pending: SandboxPending? {
    if isStopped, let name = engine?.name {
      return SandboxPending(
        name: "\(name) está apagado",
        detail: "Pasa después de reiniciar la Mac. Se enciende solo cuando analizas un repositorio.",
        button: "Encender", progress: "Encendiendo \(name)…")
    }
    guard needsImage else { return nil }
    return SandboxPending(
      name: "Falta generar la imagen del sandbox",
      detail: "Se genera sola cuando analizas un repositorio, y puede tardar unos minutos. Pasa la primera vez, y cuando "
        + "una versión nueva de mac-code-guard cambia lo que va dentro.",
      button: "Preparar", progress: "Generando la imagen del sandbox…")
  }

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
      usable: row["usable"] as? Bool == true, running: row["running"] as? Bool != false,
      imageReady: row["imageReady"] as? Bool == true))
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
    case .no: return "No lo clones (recomendación)"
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

  init(json: String) {
    self = json == "no_revisado_aparte" ? .noRevisado : (RepoLevel(rawValue: json) ?? .otro)
  }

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
    guard link.hasPrefix(osvAddressBase),
          !link.contains(where: { $0.isWhitespace }),
          let url = URL(string: link) else { return nil }
    return url
  }

  /// URLVoid solo se abre para un dominio público con forma de dominio, nunca para una IP ni para texto raro.
  var urlvoidLink: URL? {
    guard !domain.isEmpty, domain.count <= 253, !domain.contains(where: { $0.isWhitespace || $0 == "/" }),
          domain.allSatisfy({ $0.isLetter && $0.isASCII || $0.isNumber && $0.isASCII || $0 == "." || $0 == "-" }),
          let url = URL(string: urlvoidAddressBase + domain + "/") else { return nil }
    return url
  }
}

/// Una vulnerabilidad del informe estructurado.
struct RepoAdvisory: Equatable {
  var id: String
  var severity: String
  var versions: [String]
  var date: String
  var title: String
  var url: String
}

struct RepoVulnPackage: Equatable {
  var ecosystem: String
  var name: String
  var versions: [String]
  var severityCounts: [String: Int]
  var advisories: [RepoAdvisory]
}

struct RepoVulnerabilities: Equatable {
  var uniqueIds: Int
  var packageNames: Int
  var packageVersions: Int
  var versionMatches: Int
  var severityCounts: [String: Int]
  var packages: [RepoVulnPackage]

  var severityLine: String {
    let labels = [("critical", "Crítica"), ("high", "Alta"), ("medium", "Media"), ("low", "Baja"),
                  ("unknown", "Sin clasificar")]
    return labels.compactMap { name, label in
      let number = severityCounts[name] ?? 0
      return number > 0 ? "\(label) \(number)" : nil
    }.joined(separator: "  ")
  }

  var topAdvisories: [(package: String, advisory: RepoAdvisory)] {
    var rows: [(String, RepoAdvisory)] = []
    for package in packages {
      for advisory in package.advisories {
        let versions = advisory.versions.joined(separator: ",")
        rows.append((versions.isEmpty ? package.name : "\(package.name)@\(versions)", advisory))
      }
    }
    let critical = rows.filter { $0.1.severity == "critical" }
    return Array((critical.isEmpty ? rows : critical).prefix(3))
  }
}

struct RepoReviewGroup: Equatable {
  var rule: String
  var count: Int
  var heading: String
  var evidence: [String]
  var notes: [String]
}

struct RepoCoverageRow: Equatable {
  var tag: String
  var name: String
  var detail: String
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
  var packageCodeRequested: Bool
  var summary: String = ""
  var analysisPartial: Bool = false
  var vulnerabilities: RepoVulnerabilities? = nil
  var reviewWarnings: Int = 0
  var reviewGroups: [RepoReviewGroup] = []
  var coverageRows: [RepoCoverageRow] = []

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

private func repoInt(_ value: Any?) -> Int {
  max(0, (value as? Int) ?? 0)
}

private func repoStrings(_ value: Any?, limit: Int = 500, count: Int = 100) -> [String] {
  (value as? [Any] ?? []).prefix(count).map { cleanRepoText($0, limit: limit) }.filter { !$0.isEmpty }
}

func parseRepoVulnerabilities(_ value: Any?) -> RepoVulnerabilities? {
  guard let raw = value as? [String: Any] else { return nil }
  let rawCounts = raw["severity_counts"] as? [String: Any] ?? [:]
  var counts: [String: Int] = [:]
  for name in ["critical", "high", "medium", "low", "unknown"] {
    counts[name] = repoInt(rawCounts[name])
  }
  var packages: [RepoVulnPackage] = []
  for row in (raw["packages"] as? [[String: Any]] ?? []).prefix(500) {
    let name = cleanRepoText(row["name"], limit: 214)
    guard !name.isEmpty else { continue }
    let rowCounts = row["severity_counts"] as? [String: Any] ?? [:]
    var pkgCounts: [String: Int] = [:]
    for label in ["critical", "high", "medium", "low", "unknown"] {
      pkgCounts[label] = repoInt(rowCounts[label])
    }
    var advisories: [RepoAdvisory] = []
    for item in (row["advisories"] as? [[String: Any]] ?? []).prefix(500) {
      let severity = cleanRepoText(item["severity"], limit: 20)
      advisories.append(RepoAdvisory(
        id: cleanRepoText(item["id"], limit: 200), severity: severity,
        versions: repoStrings(item["versions"], limit: 80, count: 100),
        date: cleanRepoText(item["date"], limit: 20), title: cleanRepoText(item["title"], limit: maxText),
        url: cleanRepoText(item["url"], limit: 300)))
    }
    packages.append(RepoVulnPackage(
      ecosystem: cleanRepoText(row["ecosystem"], limit: 80), name: name,
      versions: repoStrings(row["versions"], limit: 80, count: 100),
      severityCounts: pkgCounts, advisories: advisories))
  }
  return RepoVulnerabilities(
    uniqueIds: repoInt(raw["unique_ids"]), packageNames: repoInt(raw["package_names"]),
    packageVersions: repoInt(raw["package_versions"]), versionMatches: repoInt(raw["version_matches"]),
    severityCounts: counts, packages: packages)
}

func parseRepoReview(_ value: Any?) -> (warnings: Int, groups: [RepoReviewGroup]) {
  guard let raw = value as? [String: Any] else { return (0, []) }
  var groups: [RepoReviewGroup] = []
  for row in (raw["groups"] as? [[String: Any]] ?? []).prefix(100) {
    let heading = cleanRepoText(row["heading"], limit: 500)
    guard !heading.isEmpty else { continue }
    groups.append(RepoReviewGroup(
      rule: cleanRepoText(row["rule"], limit: 80), count: repoInt(row["count"]), heading: heading,
      evidence: repoStrings(row["evidence"], limit: 500, count: 50),
      notes: repoStrings(row["notes"], limit: 500, count: 20)))
  }
  return (repoInt(raw["warnings"]), groups)
}

func parseRepoCoverage(_ value: Any?) -> (rows: [RepoCoverageRow], checked: Int, total: Int) {
  guard let raw = value as? [String: Any] else { return ([], 0, 0) }
  var rows: [RepoCoverageRow] = []
  let osv = raw["osv"] as? [String: Any] ?? [:]
  let osvDone = repoInt(osv["completed"]), osvTotal = repoInt(osv["total"])
  let osvStatus = cleanRepoText(osv["status"], limit: 30)
  if osvStatus == "complete" {
    rows.append(RepoCoverageRow(tag: "[OK]", name: "Consulta OSV",
      detail: "\(osvDone)/\(osvTotal)   \(repoPercent(osvDone, osvTotal))   \(repoInt(osv["flagged_malicious"])) maliciosos según OSV"))
  } else if osvStatus == "partial" {
    rows.append(RepoCoverageRow(tag: "[PARCIAL]", name: "Consulta OSV",
      detail: "\(osvDone)/\(osvTotal)   \(repoPercent(osvDone, osvTotal))   \(max(0, osvTotal - osvDone)) pendientes"))
  } else if osvStatus == "not_applicable" {
    rows.append(RepoCoverageRow(tag: "[NO APLICA]", name: "Consulta OSV", detail: "\(osvDone)/\(osvTotal)"))
  } else {
    rows.append(RepoCoverageRow(tag: "[SIN DATOS]", name: "Consulta OSV", detail: ""))
  }
  let pub = raw["publication"] as? [String: Any] ?? [:]
  let pubDone = repoInt(pub["completed"]), pubTotal = repoInt(pub["total"])
  let pubStatus = cleanRepoText(pub["status"], limit: 30)
  if pubStatus == "complete" {
    rows.append(RepoCoverageRow(tag: "[OK]", name: "Fechas de publicación",
      detail: "\(pubDone)/\(pubTotal)  \(repoPercent(pubDone, pubTotal))"))
  } else if pubStatus == "partial" {
    rows.append(RepoCoverageRow(tag: "[PARCIAL]", name: "Fechas de publicación",
      detail: "\(pubDone)/\(pubTotal)  \(repoPercent(pubDone, pubTotal))   \(max(0, pubTotal - pubDone)) pendientes"))
  } else if pubStatus == "not_applicable" {
    rows.append(RepoCoverageRow(tag: "[NO APLICA]", name: "Fechas de publicación", detail: "\(pubDone)/\(pubTotal)"))
  } else if pubStatus == "omitted" {
    rows.append(RepoCoverageRow(tag: "[OMITIDA]", name: "Fechas de publicación", detail: "No se pidió"))
  } else {
    rows.append(RepoCoverageRow(tag: "[SIN DATOS]", name: "Fechas de publicación", detail: ""))
  }
  let dom = raw["domain_scan"] as? [String: Any] ?? [:]
  let domDone = repoInt(dom["completed"]), domTotal = repoInt(dom["total"])
  let domStatus = cleanRepoText(dom["status"], limit: 30)
  if domStatus == "complete" || domStatus == "partial" {
    let extra = domStatus == "partial" ? "   \(max(0, domTotal - domDone)) incompletos" : ""
    rows.append(RepoCoverageRow(tag: domStatus == "complete" ? "[OK]" : "[PARCIAL]", name: "Búsqueda de dominios",
      detail: "\(domDone)/\(domTotal)  \(repoPercent(domDone, domTotal))\(extra)"))
  } else if domStatus == "omitted" {
    rows.append(RepoCoverageRow(tag: "[OMITIDA]", name: "Búsqueda de dominios", detail: "No se pidió"))
  } else if domStatus == "not_applicable" {
    rows.append(RepoCoverageRow(tag: "[NO APLICA]", name: "Búsqueda de dominios", detail: "\(domDone)/\(domTotal)"))
  } else {
    rows.append(RepoCoverageRow(tag: "[SIN DATOS]", name: "Búsqueda de dominios", detail: ""))
  }
  let install = raw["installation"] as? [String: Any] ?? [:]
  let installStatus = cleanRepoText(install["status"], limit: 30)
  let installReason = cleanRepoText(install["reason"], limit: 40)
  switch installStatus {
  case "complete":
    rows.append(RepoCoverageRow(tag: "[OK]", name: "Instalación aislada", detail: "Completa"))
  case "error":
    let reason: String
    switch installReason {
    case "network_unavailable": reason = "Sin acceso a Internet"
    case "timeout": reason = "Se agotó el tiempo"
    case "budget": reason = "Límite de datos"
    case "cancelled": reason = "Se canceló el análisis"
    default: reason = "No se pudo instalar"
    }
    rows.append(RepoCoverageRow(tag: "[ERROR]", name: "Instalación aislada", detail: reason))
  case "partial":
    rows.append(RepoCoverageRow(tag: "[PARCIAL]", name: "Instalación aislada", detail: "La instalación no terminó"))
  case "unavailable":
    rows.append(RepoCoverageRow(tag: "[NO DISPONIBLE]", name: "Instalación aislada", detail: "Este motor solo lee el repositorio"))
  case "not_authorized":
    rows.append(RepoCoverageRow(tag: "[NO SE INSTALÓ]", name: "Instalación aislada", detail: "Faltó la lectura o los paquetes"))
  case "not_applicable":
    rows.append(RepoCoverageRow(tag: "[NO APLICA]", name: "Instalación aislada", detail: "No hay dependencias que instalar"))
  default:
    rows.append(RepoCoverageRow(tag: "[OMITIDA]", name: "Instalación aislada",
      detail: "No se pidió instalar las dependencias"))
  }
  let traffic = raw["network_capture"] as? [String: Any] ?? [:]
  let trafficStatus = cleanRepoText(traffic["status"], limit: 30)
  if trafficStatus == "partial" {
    rows.append(RepoCoverageRow(tag: "[PARCIAL]", name: "Captura de tráfico", detail: "Registro incompleto"))
  } else if trafficStatus == "complete" {
    rows.append(RepoCoverageRow(tag: "[OK]", name: "Captura de tráfico", detail: "Completa"))
  }
  return (rows, osvDone, osvTotal)
}

private func repoPercent(_ part: Int, _ total: Int) -> String {
  guard total > 0 else { return "" }
  let value = String(format: "%.1f", 100.0 * Double(part) / Double(total))
  return value.replacingOccurrences(of: ".", with: ",") + " %"
}

func parseRepoReport(_ value: Any) -> RepoReport? {
  guard let row = value as? [String: Any], (row["v"] as? Int) == 1,
        let id = row["id"] as? String, !id.isEmpty,
        let conclusion = (row["conclusion"] as? String).flatMap(RepoConclusion.init(rawValue:)) else { return nil }
  let address = cleanRepoText(row["address"], limit: 500)
  guard !address.isEmpty else { return nil }
  let structured = (row["schema_version"] as? Int) == 1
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
  var checkedCount = coverage.count == 2 ? max(0, coverage[0]) : 0
  var totalCount = coverage.count == 2 ? max(0, coverage[1]) : 0
  var coverageRows: [RepoCoverageRow] = []
  if structured {
    let parsed = parseRepoCoverage(row["coverage"])
    checkedCount = parsed.checked
    totalCount = parsed.total
    coverageRows = parsed.rows
  }
  let decision = row["decision"] as? [String: Any] ?? [:]
  let review = structured ? parseRepoReview(row["review"]) : (0, [])
  let vulnerabilities = structured ? parseRepoVulnerabilities(row["vulnerabilities"]) : nil
  let checked = parseTime(cleanRepoText(row["checked"], limit: 60))
  return RepoReport(
    id: oneLine(visible(id), 80), address: address, branch: cleanRepoText(row["branch"], limit: 300),
    commit: cleanRepoText(row["commit"], limit: 100), conclusion: conclusion, findings: findings,
    phases: phases, installed: row["installed"] as? Bool == true,
    missing: (row["missing"] as? [String] ?? []).prefix(100).map { cleanRepoText($0, limit: 500) }.filter { !$0.isEmpty },
    unchecked: (row["unchecked"] as? [String] ?? []).prefix(100).map { cleanRepoText($0, limit: 500) }.filter { !$0.isEmpty },
    checkedCount: checkedCount, totalCount: totalCount,
    candidates: (row["candidates"] as? [String] ?? []).prefix(100).map { cleanRepoText($0, limit: 300) }.filter { !$0.isEmpty },
    text: (row["text"] as? String).map { String(visible($0).prefix(200_000)) } ?? "", checked: checked,
    packageCodeRequested: row["package_code"] as? Bool == true,
    summary: structured ? cleanRepoText(decision["summary"], limit: 4000) : "",
    analysisPartial: structured && (decision["analysis"] as? String) == "partial",
    vulnerabilities: vulnerabilities,
    reviewWarnings: review.0, reviewGroups: review.1, coverageRows: coverageRows)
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
  if report.vulnerabilities != nil || !report.reviewGroups.isEmpty || !report.coverageRows.isEmpty {
    var parts: [String] = []
    if let vuln = report.vulnerabilities, vuln.uniqueIds > 0 {
      parts.append("\(vuln.uniqueIds) \(vuln.uniqueIds == 1 ? "aviso único" : "avisos únicos")")
    }
    if report.reviewWarnings > 0 {
      parts.append("\(report.reviewWarnings) \(report.reviewWarnings == 1 ? "aviso" : "avisos") para revisar")
    }
    if !report.missing.isEmpty { parts.append("análisis incompleto") }
    return parts.isEmpty ? "Sin hallazgos" : parts.joined(separator: " y ")
  }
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
