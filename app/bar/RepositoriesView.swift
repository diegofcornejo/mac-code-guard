// La sección «Repositorios»: analizar un repositorio antes de clonarlo y ver lo que quedó de cada análisis. El estado
// del sandbox y el contenido de los informes se leen en Repositories.swift.

import AppKit
import SwiftUI

/// Arma un análisis, lo corre en segundo plano y publica el resultado. Copiar lo pide la vista.
final class RepoActions: ObservableObject {
  @Published private(set) var isRunning = false
  @Published private(set) var failure: String?
  @Published var shown: RepoReport?
  @Published var address = ""
  /// Recuerda la última elección; la primera vez, marcada.
  @Published var install: Bool {
    didSet { UserDefaults.standard.set(install, forKey: Self.installKey) }
  }

  private static let installKey = "repoInstallDependencies"
  private let monitor: Monitor

  init(_ monitor: Monitor) {
    self.monitor = monitor
    let saved = UserDefaults.standard.object(forKey: Self.installKey) as? Bool
    install = saved ?? true
  }

  func analyze(install: Bool) {
    let wanted = address.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !isRunning, !wanted.isEmpty else { return }
    isRunning = true
    failure = nil
    monitor.analyzeRepo(wanted, install: install) { [self] outcome in
      isRunning = false
      if let report = parseRepoOutcome(outcome) {
        shown = report
        failure = nil
        monitor.refresh()
      } else if outcome.code == 130 {
        failure = "Se canceló el análisis."
      } else {
        failure = problem(.analyzeRepo(wanted, install), outcome) ?? "No se pudo analizar el repositorio."
      }
    }
  }

  func analyzeAgain(_ report: RepoReport) {
    address = report.address
    install = report.phases["install"] == true
    shown = nil
    analyze(install: install)
  }

  func show(_ report: RepoReport?) { shown = report }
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
      HStack(spacing: 12) {
        if actions.isRunning {
          ProgressView().controlSize(.small)
          Text(verbatim: "Analizando…").foregroundStyle(.secondary)
        } else {
          Button("Analizar") { actions.analyze(install: actions.install && monitor.sandbox.installs) }
            .buttonStyle(.borderedProminent)
            .disabled(actions.address.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        }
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
      }
    }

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
    return parts.joined(separator: " · ")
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
        Button("Ver el reporte en OSV") { NSWorkspace.shared.open(url) }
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
        }
      }
    }
  }

  // --- Sin sandbox ---

  private var missingSandbox: some View {
    SwiftUI.Section {
      HStack(spacing: 12) {
        RowText(
          name: "Falta el sandbox",
          detail: "Es una máquina virtual que no ve tus carpetas ni tu red, y se borra al terminar. Apple container es "
            + "gratis, y macOS te pedirá la contraseña para instalarlo.")
        Button("Descargar…") { NSWorkspace.shared.open(URL(string: "https://github.com/apple/container")!) }
          .buttonStyle(.borderedProminent)
      }
      HStack(spacing: 12) {
        RowText(
          name: "¿Ya usas otro?",
          detail: "También sirven Colima y Docker Sandboxes. Con Docker Desktop u OrbStack solo se puede leer el "
            + "repositorio.")
        Button("Buscar otra vez", action: find)
      }
    }
  }
}
