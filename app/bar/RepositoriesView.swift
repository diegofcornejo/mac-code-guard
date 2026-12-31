// La sección «Repositorios»: analizar un repositorio antes de clonarlo y ver lo que quedó de cada análisis. El estado
// del sandbox y el contenido de los informes se leen en Repositories.swift.

import AppKit
import SwiftUI

/// Arma un análisis, lo corre en segundo plano y publica el resultado. Copiar lo pide la vista.
final class RepoActions: ObservableObject {
  @Published private(set) var isRunning = false
  @Published private(set) var failure: String?
  @Published private(set) var isCloning = false
  @Published private(set) var cloneMessage: String?
  @Published private(set) var cloneProblem: String?
  @Published var shown: RepoReport?
  @Published var address = ""
  /// Recuerda la última elección; la primera vez, marcada.
  @Published var install: Bool {
    didSet { UserDefaults.standard.set(install, forKey: Self.installKey) }
  }

  /// Revisar el código de todos los paquetes; la primera vez, apagada.
  @Published var packageCode: Bool {
    didSet { UserDefaults.standard.set(packageCode, forKey: Self.packageCodeKey) }
  }

  private static let installKey = "repoInstallDependencies"
  private static let packageCodeKey = "repoReviewPackageCode"
  private let monitor: Monitor

  init(_ monitor: Monitor) {
    self.monitor = monitor
    let saved = UserDefaults.standard.object(forKey: Self.installKey) as? Bool
    install = saved ?? true
    let savedCode = UserDefaults.standard.object(forKey: Self.packageCodeKey) as? Bool
    packageCode = savedCode ?? false
  }

  func analyze(install: Bool, packageCode: Bool) {
    let wanted = address.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !isRunning, !wanted.isEmpty else { return }
    isRunning = true
    failure = nil
    monitor.analyzeRepo(wanted, install: install, packageCode: packageCode) { [self] outcome in
      isRunning = false
      if let report = parseRepoOutcome(outcome) {
        shown = report
        failure = nil
        monitor.refresh()
      } else if outcome.code == 130 {
        failure = "Se canceló el análisis."
      } else {
        failure = problem(.analyzeRepo(wanted, install, packageCode), outcome) ?? "No se pudo analizar el repositorio."
      }
      monitor.loadSandbox()
    }
  }

  func analyzeAgain(_ report: RepoReport) {
    address = report.address
    install = report.phases["install"] == true
    packageCode = report.packageCodeRequested
    shown = nil
    analyze(install: install, packageCode: packageCode)
  }

  func show(_ report: RepoReport?) {
    shown = report
    cloneMessage = nil
    cloneProblem = nil
  }

  func clone(_ report: RepoReport, into parent: String) {
    guard !isCloning else { return }
    isCloning = true
    cloneMessage = nil
    cloneProblem = nil
    monitor.cloneRepo(report.address, branch: report.branch, commit: report.commit, parent: parent) { [self] outcome in
      isCloning = false
      let object = try? JSONSerialization.jsonObject(with: Data(outcome.output.utf8)) as? [String: Any]
      let message = object?["message"] as? String
      if outcome.code == 0, object?["ok"] as? Bool == true {
        cloneMessage = oneLine(visible(message ?? "Se clonó el repositorio."), 600)
      } else {
        cloneProblem = oneLine(visible(message ?? problem(.cloneRepo(address: report.address, branch: report.branch,
                                                                   commit: report.commit, parent: parent), outcome)
                                        ?? "No se pudo clonar el repositorio."), 600)
      }
    }
  }

  func forget(_ report: RepoReport) {
    monitor.removeReport(report.id) { [self] outcome in
      if outcome.code == 0, let object = try? JSONSerialization.jsonObject(with: Data(outcome.output.utf8)) as? [String: Any],
         object["ok"] as? Bool == true {
        if shown?.id == report.id { show(nil) }
        monitor.refresh()
      } else {
        failure = problem(.removeReport(report.id), outcome)
      }
    }
  }
}

/// Un informe solo sale si el programa terminó con 0, 1 o 2 y su salida es un JSON con la forma esperada.
func parseRepoOutcome(_ outcome: Outcome) -> RepoReport? {
  guard [0, 1, 2].contains(outcome.code),
        let object = try? JSONSerialization.jsonObject(with: Data(outcome.output.utf8)) else { return nil }
  return parseRepoReport(object)
}

struct RepositoriesView: View {
  @ObservedObject var monitor: Monitor
  @ObservedObject var actions: RepoActions
  let openSandboxSettings: () -> Void
  let find: () -> Void

  var body: some View {
    SectionPage {
      HStack(alignment: .top, spacing: 12) {
        SectionTitle(
          title: "Repositorios",
          text: "Analiza un repositorio antes de clonarlo. Nada de él se ejecuta en tu Mac.")
        Spacer(minLength: 0)
        Button("Ajustes del sandbox", action: openSandboxSettings)
      }
    } rows: {
      if let report = actions.shown {
        result(report)
      } else {
        if monitor.sandbox.engine == nil { missingSandbox } else { form }
        history
      }
    }
  }

  // --- Analizar ---

  private var form: some View {
    SwiftUI.Section {
      VStack(alignment: .leading, spacing: 6) {
        Text(verbatim: "Dirección del repositorio").font(.callout).foregroundStyle(.secondary)
        TextField("github.com/dueño/repositorio", text: $actions.address)
          .textFieldStyle(.roundedBorder).disabled(actions.isRunning)
          .accessibilityLabel("Dirección del repositorio")
      }
      Toggle(isOn: $actions.install) {
        RowText(
          name: "Instalar también las dependencias, dentro del sandbox",
          detail: monitor.sandbox.installs
            ? "Muestra a qué se conectan y qué archivos tocan. Tarda más."
            : "No está disponible con este motor.")
      }
      .disabled(!monitor.sandbox.installs || actions.isRunning)
      .accessibilityLabel("Instalar también las dependencias, dentro del sandbox")
      Toggle(isOn: $actions.packageCode) {
        RowText(
          name: "Revisar el código de todos los paquetes",
          detail: "Descarga y lee cada paquete, también los indirectos, para buscar dominios escritos en su código. "
            + "Tarda varios minutos más y no ejecuta nada. OSV y las fechas se consultan siempre.")
      }
      .disabled(actions.isRunning)
      .accessibilityLabel("Revisar el código de todos los paquetes")
      HStack(spacing: 12) {
        if actions.isRunning {
          ProgressView().controlSize(.small)
          Text(verbatim: "Analizando…").foregroundStyle(.secondary)
        } else {
          Button("Analizar") {
            actions.analyze(install: actions.install && monitor.sandbox.installs, packageCode: actions.packageCode)
          }
            .buttonStyle(.borderedProminent)
            .disabled(actions.address.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        }
      }
      if monitor.sandbox.needsImage {
        RowText(
          name: "Falta generar la imagen del sandbox",
          detail: "Se arma desde la receta del guard con las listas de dominios que valen en esta Mac; puede tardar "
            + "unos minutos. Su etiqueta es siempre mac-code-guard-sandbox:1.1.0; si cambias las listas, no se vuelve "
            + "a armar.")
      }
      if let failure = actions.failure {
        RowText(name: "No se pudo analizar", detail: failure)
      }
    }
  }

  // --- Un resultado ---

  @ViewBuilder private func result(_ report: RepoReport) -> some View {
    SwiftUI.Section {
      HStack(alignment: .top, spacing: 12) {
        VStack(alignment: .leading, spacing: 3) {
          Text(verbatim: report.conclusion.title).font(.title3.bold())
            .foregroundStyle(Tone.of(report.conclusion.level).text)
          Text(verbatim: report.address).font(.callout.monospaced()).textSelection(.enabled)
          Text(verbatim: meta(report)).font(.callout).foregroundStyle(.secondary)
          if !report.summary.isEmpty {
            Text(verbatim: report.summary).font(.callout).textSelection(.enabled)
          }
        }
        Spacer(minLength: 0)
        Button("‹ Volver") { actions.show(nil) }.accessibilityLabel("Volver a Repositorios")
      }
      ForEach(Array(report.steps.enumerated()), id: \.offset) { _, step in
        HStack(spacing: 8) {
          Image(systemName: step.done ? "checkmark.circle.fill" : "questionmark.circle")
            .foregroundStyle(step.done ? Tone.green.text : Tone.orange.text).accessibilityHidden(true)
          RowText(name: step.name, detail: step.detail)
        }
      }
      HStack(spacing: 12) {
        Button("Copiar informe") { copyToClipboard(report.text) }
        Button("Analizar otra vez") { rerun(report) }.disabled(actions.isRunning)
        Button(report.conclusion == .no ? "Clonar de todos modos…" : "Clonar…") { startClone(report) }
          .disabled(actions.isCloning)
        if actions.isCloning {
          ProgressView().controlSize(.small)
          Text(verbatim: "Clonando…").foregroundStyle(.secondary)
        }
      }
      if let message = actions.cloneMessage {
        Text(verbatim: message).font(.callout).textSelection(.enabled)
      }
      if let problem = actions.cloneProblem {
        RowText(name: "No se pudo clonar", detail: problem)
      }
    }

    structuredSections(report)

    if !report.missing.isEmpty {
      SwiftUI.Section("ANÁLISIS INCOMPLETO") {
        ForEach(Array(report.missing.enumerated()), id: \.offset) { _, line in
          Text(verbatim: line).textSelection(.enabled)
        }
      }
    }

    ForEach(Array(report.findingsByLevel.enumerated()), id: \.offset) { _, group in
      SwiftUI.Section(group.level.heading) {
        ForEach(Array(group.findings.enumerated()), id: \.offset) { _, finding in
          findingView(finding)
        }
      }
    }

    if !report.unchecked.isEmpty {
      SwiftUI.Section("SIN COMPROBAR, que no cambia la conclusión") {
        ForEach(Array(report.unchecked.enumerated()), id: \.offset) { _, line in
          Text(verbatim: line).textSelection(.enabled)
        }
      }
    }
  }

  private func meta(_ report: RepoReport) -> String {
    var parts: [String] = []
    if !report.branch.isEmpty { parts.append("Rama: " + report.branch) }
    if !report.shortCommit.isEmpty { parts.append("versión " + report.shortCommit) }
    if report.analysisPartial { parts.append("análisis parcial") }
    return parts.joined(separator: " · ")
  }

  @ViewBuilder private func structuredSections(_ report: RepoReport) -> some View {
    if let vuln = report.vulnerabilities, vuln.uniqueIds > 0 || !vuln.packages.isEmpty {
      SwiftUI.Section("VULNERABILIDADES · OSV") {
        RowText(
          name: "\(vuln.uniqueIds) avisos únicos en \(vuln.packageNames) paquetes",
          detail: "\(vuln.versionMatches) coincidencias en \(vuln.packageVersions) versiones · \(vuln.severityLine)")
        ForEach(Array(vuln.topAdvisories.enumerated()), id: \.offset) { _, row in
          VStack(alignment: .leading, spacing: 2) {
            Text(verbatim: "[\(row.advisory.severity.uppercased())] \(row.package)  \(row.advisory.id)")
              .font(.callout.monospaced())
            if !row.advisory.title.isEmpty {
              Text(verbatim: "│ " + row.advisory.title).font(.callout).textSelection(.enabled)
            }
            if !row.advisory.url.isEmpty, let url = URL(string: row.advisory.url),
               row.advisory.url.hasPrefix(osvAddressBase) {
              Link("Ver el reporte en OSV", destination: url)
            }
          }
        }
      }
    }
    if !report.reviewGroups.isEmpty {
      SwiftUI.Section("INDICADORES PARA REVISIÓN") {
        RowText(name: "\(report.reviewWarnings) avisos en \(report.reviewGroups.count) categorías",
                detail: "")
        ForEach(Array(report.reviewGroups.enumerated()), id: \.offset) { _, group in
          VStack(alignment: .leading, spacing: 2) {
            Text(verbatim: "[AVISO] " + group.heading).font(.callout.bold())
            ForEach(Array(group.evidence.enumerated()), id: \.offset) { _, line in
              Text(verbatim: "│ " + line).font(.callout.monospaced()).textSelection(.enabled)
            }
            ForEach(Array(group.notes.enumerated()), id: \.offset) { _, line in
              Text(verbatim: line).font(.caption).foregroundStyle(.secondary)
            }
          }
        }
      }
    }
    if !report.coverageRows.isEmpty {
      SwiftUI.Section("COBERTURA") {
        ForEach(Array(report.coverageRows.enumerated()), id: \.offset) { _, row in
          HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(verbatim: row.tag).font(.callout.monospaced())
            Text(verbatim: row.name).font(.callout)
            Spacer(minLength: 4)
            Text(verbatim: row.detail).font(.callout).foregroundStyle(.secondary)
          }
        }
      }
    }
  }

  private func rerun(_ report: RepoReport) {
    actions.analyzeAgain(report)
  }

  @ViewBuilder private func findingView(_ finding: RepoFinding) -> some View {
    VStack(alignment: .leading, spacing: 2) {
      Text(verbatim: finding.title).fontWeight(.semibold)
      if !finding.detail.isEmpty {
        Text(verbatim: finding.detail).font(.callout).foregroundStyle(.secondary)
          .fixedSize(horizontal: false, vertical: true)
      }
      ForEach(Array(lines(finding).enumerated()), id: \.offset) { _, line in
        Text(verbatim: "│ " + line).font(.callout.monospaced()).textSelection(.enabled)
      }
      if !finding.action.isEmpty {
        Text(verbatim: "→ " + finding.action).font(.callout).fixedSize(horizontal: false, vertical: true)
      }
      if let url = finding.safeLink {
        Button("Ver el reporte en OSV") { show(url) }
      }
      if let url = finding.urlvoidLink {
        HStack(spacing: 8) {
          Button("Ver en URLVoid") { show(url) }
          Text(verbatim: "Un resultado limpio ahí no garantiza nada.").font(.callout).foregroundStyle(.secondary)
        }
      }
    }
    .frame(maxWidth: .infinity, alignment: .leading)
    .padding(.vertical, 2)
  }

  private func lines(_ finding: RepoFinding) -> [String] {
    [finding.what, finding.place, finding.also, finding.fragment].filter { !$0.isEmpty }
  }

  // --- Análisis anteriores ---

  @ViewBuilder private var history: some View {
    SwiftUI.Section("Análisis anteriores") {
      if monitor.repos.isEmpty {
        Text(verbatim: "Todavía no has analizado ningún repositorio.").foregroundStyle(.secondary)
      } else {
        ForEach(monitor.repos) { report in
          Button {
            actions.show(report)
          } label: {
            HStack(spacing: 12) {
              VStack(alignment: .leading, spacing: 1) {
                Text(verbatim: report.address).font(.callout.monospaced()).lineLimit(1).truncationMode(.middle)
                Text(verbatim: report.conclusion.title + " · " + repoSummary(report)).font(.callout)
                  .foregroundStyle(.secondary)
              }
              Spacer(minLength: 0)
              Text(verbatim: report.checked.map { dayOrTime($0, now: Date()) } ?? "")
                .font(.callout).foregroundStyle(.secondary).fixedSize()
            }
          }
          .buttonStyle(.plain)
          .accessibilityLabel(Text(verbatim: "\(report.address), \(report.conclusion.title), \(repoSummary(report))"))
          Button("Quitar") { confirmForget(report) }
            .accessibilityLabel(Text(verbatim: "Quitar \(report.address) del historial"))
        }
      }
    }
  }

  private func startClone(_ report: RepoReport) {
    guard let window = appWindow() else { return }
    if report.conclusion == .no {
      let alert = NSAlert()
      alert.messageText = "No lo clones (recomendación)"
      alert.informativeText = "El análisis encontró alertas. ¿Clonarlo de todos modos?"
      alert.addButton(withTitle: "Cancelar")
      alert.addButton(withTitle: "Clonar de todos modos")
      alert.beginSheetModal(for: window) { [self] response in
        if response == .alertSecondButtonReturn { chooseFolder(toClone: report) }
      }
    } else {
      chooseFolder(toClone: report)
    }
  }

  private func chooseFolder(toClone report: RepoReport) {
    guard let window = appWindow() else { return }
    let panel = NSOpenPanel()
    panel.canChooseDirectories = true
    panel.canChooseFiles = false
    panel.canCreateDirectories = true
    panel.allowsMultipleSelection = false
    panel.prompt = "Clonar aquí"
    panel.message = "Elige la carpeta donde clonar el repositorio analizado."
    panel.beginSheetModal(for: window) { [self] response in
      if response == .OK, let url = panel.url { actions.clone(report, into: url.path) }
    }
  }

  private func confirmForget(_ report: RepoReport) {
    guard let window = appWindow() else { return }
    let alert = NSAlert()
    alert.messageText = "Quitar el análisis"
    alert.informativeText = "Se borra del historial «\(report.address)». El repositorio no se toca."
    alert.addButton(withTitle: "Cancelar")
    alert.addButton(withTitle: "Quitar")
    alert.beginSheetModal(for: window) { [self] response in
      if response == .alertSecondButtonReturn { actions.forget(report) }
    }
  }

  // --- Sin sandbox ---

  private var missingSandbox: some View {
    SwiftUI.Section {
      HStack(spacing: 12) {
        if monitor.sandboxInstalling {
          ProgressView().controlSize(.small)
          RowText(name: "Descargando Apple container…",
                  detail: "Se comprueban la huella y la firma de Apple. Después se abre el instalador y, si es la "
                    + "primera vez, se genera la imagen del sandbox; puede tardar unos minutos.")
        } else {
          RowText(
            name: "Falta el sandbox",
            detail: "Es una máquina virtual que no ve tus carpetas ni tu red, y se borra al terminar. Apple container "
              + "es gratis, y macOS te pedirá la contraseña para instalarlo.")
          Button("Descargar…") { monitor.installSandbox() }.buttonStyle(.borderedProminent)
        }
      }
      if let problem = monitor.sandboxInstallProblem {
        RowText(name: "No se pudo instalar Apple container", detail: problem)
      }
      HStack(spacing: 12) {
        RowText(
          name: "¿Ya usas otro?",
          detail: "Por ahora también sirve Colima. Podman, muy pronto.")
        Button("Revisar otra vez", action: find)
      }
    }
  }
}
