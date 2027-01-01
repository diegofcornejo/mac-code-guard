// La sección «Ajustes».

import AppKit
import SwiftUI

/// Si se ve el ícono, según lo que eligió la persona.
final class IconSwitch: ObservableObject {
  @Published var isOn: Bool
  init(isOn: Bool) { self.isOn = isOn }
}

/// Cambiar cuánto esperan npm, pnpm, bun y yarn.
final class WaitActions: ObservableObject {
  /// Un cuadro en la ventana, con esos dos botones, o con «Entendido» si no hay. Recibe si la persona pulsó el primero.
  typealias Ask = (_ title: String, _ text: String, _ buttons: [String], _ then: @escaping (Bool) -> Void) -> Void

  @Published private(set) var isBusy = false
  private let monitor: Monitor
  private let copy: (String) -> Void
  private let ask: Ask

  /// `copy` es copyToClipboard, menos en las pruebas.
  init(_ monitor: Monitor, copy: @escaping (String) -> Void = copyToClipboard, ask: @escaping Ask) {
    (self.monitor, self.copy, self.ask) = (monitor, copy, ask)
  }

  func chooseNpmGuard(_ on: Bool) {
    if on { return monitor.setNpmGuard(true) }
    ask("¿Apagar npm-guard?",
        "No se revisarán los paquetes ni los proyectos antes de instalarlos. Yarn 1 dejará de esperar y podrá ejecutar los scripts de todos los paquetes. Los ajustes propios de los gestores no cambian.",
        ["Apagar npm-guard", "Cancelar"]) { [self] yes in
      if yes { monitor.setNpmGuard(false) }
    }
  }

  /// Elegir no cambia nada hasta confirmar.
  func choose(_ days: Int?) {
    objectWillChange.send()  // por si el menú se quedó en esa línea: vuelve al número que vale
    guard let days, days != monitor.wait.days, !isBusy else { return }
    let change = WaitChange(was: monitor.wait.days, days: days)
    ask(change.question.title, change.question.text, [change.button, "Cancelar"]) { [self] follows in
      if follows { apply(change) }
    }
  }

  private func apply(_ change: WaitChange) {
    isBusy = true
    monitor.changeWait(change) { [self] result in
      isBusy = false
      switch result {
      case .done, .cancelled: break
      case .failed(let reason): ask("No se cambió nada", reason, []) { _ in }
      case .partly(let lines):
        let apart = lines.replacingOccurrences(of: "\n", with: "\n\n")
        ask(Order.updateWait(was: change.old).failure, apart, ["Copiar", "Cerrar"]) { [self] in if $0 { copy(lines) } }
      }
    }
  }
}

/// Buscar una versión nueva ahora, y dejar la nota de cómo fue. E instalarla: en la Terminal, donde `sudo` acepta la huella, o con
/// el cuadro de macOS si la persona no es administradora, porque ahí puede poner su contraseña alguien que lo sea.
final class UpdateActions: ObservableObject {
  typealias Ask = (_ title: String, _ text: String, _ buttons: [String], _ then: @escaping (Bool) -> Void) -> Void

  @Published private(set) var isBusy = false
  @Published private(set) var note: String?
  @Published private(set) var isInstalling = false
  @Published private(set) var installNote: String?
  @Published private(set) var installProblem: String?
  private var isAsking = false  // con la pregunta a la vista, o mientras se abre la Terminal
  private let monitor: Monitor
  private let copy: (String) -> Void
  private let open: (String, @escaping (Bool) -> Void) -> Void
  private let canUseSudo: () -> Bool
  private let ask: Ask

  /// Lo que no se pasa es lo de verdad, menos en las pruebas. `ask` es la de la ventana.
  init(
    _ monitor: Monitor, copy: @escaping (String) -> Void = copyToClipboard,
    open: @escaping (String, @escaping (Bool) -> Void) -> Void = openInTerminal,
    isAdministrator: @escaping () -> Bool = isAdministrator, ask: @escaping Ask
  ) {
    (self.monitor, self.copy, self.open, canUseSudo, self.ask) = (monitor, copy, open, isAdministrator, ask)
  }

  func search() {
    guard !isBusy else { return }
    isBusy = true
    note = nil
    if !isInstalling { installNote = nil }  // se ve la nota de esta búsqueda
    monitor.ask(.checkUpdate) { [self] outcome in
      isBusy = false
      note = problem(.checkUpdate, outcome) ?? oneLine(outcome.output, 240)
    }
  }

  /// Pregunta, y abre la Terminal. Ahí sigue install/update.command.
  func install(_ version: String) {
    guard !isInstalling, !isAsking, canUpdate() else { return }
    isAsking = true
    let inTerminal = canUseSudo()
    ask("Instalar mac-code-guard \(version)",
        inTerminal
          ? "Se abrirá la Terminal: ahí se descarga la versión publicada, se compila y se instala. Te pedirá la contraseña, o la huella si la activaste para sudo."
          : "Se descargará la versión publicada, se compilará y se instalará en tu Mac. macOS pedirá la contraseña de un administrador.",
        [inTerminal ? "Abrir la Terminal" : "Instalar", "Cancelar"]) { [self] yes in
      guard yes, canUpdate() else {  // pudo aparecer una alerta con la pregunta a la vista
        isAsking = false
        return
      }
      if inTerminal {
        openUpdater()
      } else {
        isAsking = false
        begin(version)
      }
    }
  }

  private func canUpdate() -> Bool {
    guard monitor.hasUnresolvedAlert else { return true }
    ask("No se puede actualizar", "Hay una alerta sin resolver. Atiéndela antes de instalar una versión nueva.", []) { _ in }
    return false
  }

  private func openUpdater() {
    (installNote, installProblem) = (nil, nil)
    open(monitor.place.updater) { [self] opened in
      isAsking = false
      if opened {
        installNote = "Se abrió la Terminal: sigue ahí. Si la cerraste, puedes empezar otra vez."
      } else {
        offerCommand("zsh \"\(monitor.place.code)/install/update.command\"", ask: ask, copy: copy)
      }
    }
  }

  // --- Con el cuadro de macOS ---

  /// Prepara, pide la contraseña, termina de configurar y reinicia la app.
  private func begin(_ version: String) {
    isInstalling = true
    installProblem = nil
    installNote = "Preparando la actualización…"
    monitor.ask(.updatePrepare(version), limit: 600) { [self] outcome in
      guard outcome.code == 0, let step = parseUpdateStep(outcome), step.ok, !step.stage.isEmpty else {
        isInstalling = false
        installNote = nil
        installProblem = updateMessage(outcome, fallback: "No se pudo preparar la actualización.")
        return
      }
      installNote = "Pidiendo permiso para instalar…"
      monitor.change(.update(stage: step.stage), []) { [self] result in
        switch result {
        case .done:
          finish(version)
        case .cancelled:
          isInstalling = false
          installNote = nil
          installProblem = "No se instaló nada: se canceló la contraseña."
        case .failed(let reason), .partly(let reason):
          isInstalling = false
          installNote = nil
          installProblem = reason
        }
      }
    }
  }

  private func finish(_ version: String) {
    installNote = "Terminando la instalación…"
    monitor.ask(.updateFinish(version), limit: 600) { [self] outcome in
      guard outcome.code == 0, let step = parseUpdateStep(outcome), step.ok else {
        isInstalling = false
        installNote = nil
        installProblem = updateMessage(outcome, fallback: "La actualización quedó instalada, pero no se terminó de configurar.")
        return
      }
      isInstalling = false
      installNote = step.message.isEmpty ? "Actualización instalada." : step.message
      installProblem = nil
    }
  }

  private func updateMessage(_ outcome: Outcome, fallback: String) -> String {
    if let step = parseUpdateStep(outcome), !step.message.isEmpty { return step.message }
    let said = String(visible((outcome.error.isEmpty ? outcome.output : outcome.error)).unicodeScalars.prefix(1200))
    return said.isEmpty ? fallback : said
  }
}

struct SettingsView: View {
  @ObservedObject var monitor: Monitor
  @ObservedObject var choice: WindowChoice
  @ObservedObject var notifier: Notifier
  @ObservedObject var icon: IconSwitch
  @ObservedObject var wait: WaitActions
  @ObservedObject var updates: UpdateActions
  @ObservedObject var uninstall: UninstallActions
  let showIcon: (Bool) -> Void
  let open: (Destination) -> Void

  var body: some View {
    ScrollViewReader { page in
      parts.onChange(of: choice.showsUninstall, initial: true) {
        guard choice.showsUninstall else { return }
        choice.showsUninstall = false
        DispatchQueue.main.async { page.scrollTo(Self.uninstallRow, anchor: .bottom) }  // la fila puede no estar todavía
      }
    }
  }

  private static let uninstallRow = "uninstall"

  private var parts: some View {
    SectionPage {
      VStack(alignment: .leading, spacing: 14) {
        SectionTitle(
          title: "Ajustes",
          text: choice.settingsPart == .general
            ? "Configura el ícono, la revisión de paquetes y la espera antes de instalar versiones nuevas."
            : "Una máquina virtual que no ve tus carpetas ni tu red, y se borra al terminar.")
        Picker("Partes de «Ajustes»", selection: $choice.settingsPart) {
          ForEach(SettingsPart.allCases, id: \.self) { Text(verbatim: $0.name).tag($0) }
        }
        .pickerStyle(.segmented).labelsHidden().fixedSize()
      }
    } rows: {
      if choice.settingsPart == .general { general } else { sandbox }
    }
  }

  // --- General ---

  @ViewBuilder private var general: some View {
    SwiftUI.Section {
      Toggle(isOn: Binding(get: { icon.isOn }, set: showIcon)) {
        RowText(
          name: "Mostrar el ícono en la barra de menú",
          detail: "Escondido, vuelve solo si hay una alerta o si la vigilancia se detiene.")
      }
      .accessibilityLabel("Mostrar el ícono en la barra de menú")
    }
    SwiftUI.Section("Instalación de paquetes") {
      if let enabled = monitor.npmGuard {
        Toggle(isOn: Binding(get: { enabled }, set: wait.chooseNpmGuard)) {
          RowText(name: "Activar npm-guard", detail: enabled
            ? "Revisa paquetes y proyectos antes de instalar con npm, pnpm, bun o yarn."
            : "Apagado. Yarn 1 no espera y puede ejecutar los scripts de todos los paquetes.")
        }
        .accessibilityLabel("Activar npm-guard")
        .disabled(monitor.savingNpmGuard)
      } else {
        RowText(name: "npm-guard", detail: "Estado desconocido. Se volverá a consultar automáticamente.")
      }
      if let problem = monitor.npmGuardProblem {
        RowText(name: "No se pudo cambiar npm-guard", detail: problem)
      }
    }
    SwiftUI.Section("Versiones nuevas de los paquetes") { waitRow }
    SwiftUI.Section("Permisos de macOS") {
      if let row = permissionRow(monitor.report.rows) { permission(row, .privacy) }
      permission(notificationsRow(isAllowed: notifier.isAllowed), .notifications)
    }
    SwiftUI.Section("Versión") { version }
    SwiftUI.Section("Desinstalar") {
      HStack(spacing: 12) {
        RowText(
          name: "Quitar mac-code-guard de esta Mac",
          detail: "Puedes dejar las protecciones de npm, pnpm, bun y yarn.")
        Button("Desinstalar…", action: uninstall.start).disabled(uninstall.isBusy)
      }
      .id(Self.uninstallRow)
    }
  }

  // --- Sandbox ---

  @ViewBuilder private var sandbox: some View {
    if monitor.sandbox.engine == nil { missingSandbox } else { installedSandbox }
    SwiftUI.Section("Al clonar") { cloneRow }
    if monitor.sandbox.engine != nil {
      agentsSection
      ownersSection
    }
  }

  @ViewBuilder private var agentsSection: some View {
    SwiftUI.Section("Agentes") {
      ForEach(monitor.sandbox.agents, id: \.id) { agent in
        if agent.installed {
          Toggle(isOn: Binding(get: { agent.enabled }, set: { monitor.setAgent(agent.id, on: $0) })) {
            RowText(name: agent.name, detail: agentDetail(agent))
          }
          .toggleStyle(.switch)
          .accessibilityLabel(Text(verbatim: agent.name))
        } else {
          HStack {
            Text(verbatim: agent.name)
            Spacer(minLength: 0)
            Text(verbatim: "No está instalado").foregroundStyle(.secondary)
          }
        }
      }
      if let problem = monitor.agentProblem {
        RowText(name: "No se pudo cambiar el aviso", detail: problem)
      }
    }
  }

  private func agentDetail(_ agent: AgentStatus) -> String {
    if agent.needsApproval { return "Falta tu aprobación: abre Codex y escribe /hooks" }
    if agent.id == "gemini" { return "Antigravity CLI o Gemini CLI" }
    return agent.enabled ? "Se detiene y te pregunta antes de clonar." : "Detiene los clones de dueños desconocidos."
  }

  private var ownersSection: some View {
    SwiftUI.Section("Dueños en los que confías") {
      if monitor.sandbox.owners.isEmpty {
        Text(verbatim: "Todavía no confías en ningún dueño.").foregroundStyle(.secondary)
      } else {
        ForEach(monitor.sandbox.owners, id: \.self) { owner in
          HStack(spacing: 12) {
            Text(verbatim: owner).font(.callout.monospaced()).lineLimit(1).truncationMode(.middle)
            Spacer(minLength: 0)
            Button("Quitar") { monitor.setOwner(owner, on: false) }
              .accessibilityLabel(Text(verbatim: "Quitar \(owner) de los dueños en los que confías"))
          }
        }
      }
      Button("Agregar dueño…") { addOwner() }
    }
  }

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
            name: "No hay ningún motor instalado",
            detail: "Apple container es gratis. macOS te pedirá la contraseña para instalarlo.")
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
        Button("Revisar otra vez") { monitor.loadSandbox() }
      }
    }
  }

  @ViewBuilder private var installedSandbox: some View {
    SwiftUI.Section("Motores") {
      ForEach(monitor.sandbox.engines, id: \.engine) { status in
        HStack(spacing: 12) {
          RowText(name: status.engine.name, detail: engineDetail(status))
          if status.engine == monitor.sandbox.engine {
            Text(verbatim: "✓ En uso").foregroundStyle(Tone.green.text).fontWeight(.semibold).fixedSize()
          } else if status.engine == .podman {
            Text(verbatim: "Muy pronto").foregroundStyle(.secondary).fixedSize()
          } else if status.installed && status.usable {
            Button("Usar este") { monitor.setSandboxEngine(status.engine) }
              .accessibilityLabel(Text(verbatim: "Usar \(status.engine.name) para el sandbox"))
          } else if status.installed {
            Text(verbatim: "Todavía no se conecta").foregroundStyle(.secondary).fixedSize()
          } else {
            Text(verbatim: "No está instalado").foregroundStyle(.secondary).fixedSize()
          }
        }
      }
      if let problem = monitor.sandboxEngineProblem {
        RowText(name: "No se pudo cambiar el motor", detail: problem)
      }
      Button("Revisar otra vez") { monitor.loadSandbox() }
    }
    SwiftUI.Section("Imagen del sandbox") {
      if monitor.sandbox.imageReady {
        RowText(name: "Lista", detail: "La imagen del sandbox ya está preparada en el motor.")
      } else if monitor.sandboxPreparing {
        HStack(spacing: 12) {
          ProgressView().controlSize(.small)
          RowText(
            name: "Generando la imagen del sandbox…",
            detail: "Se arma con la receta del guard y las listas de dominios que valen en esta Mac. Puede tardar unos "
              + "minutos.")
        }
      } else {
        HStack(spacing: 12) {
          RowText(
            name: "Falta preparar la imagen",
            detail: "Se arma con la receta del guard y las listas de dominios que valen en esta Mac, y se queda en el "
              + "motor. Puede tardar unos minutos. Su etiqueta es siempre mac-code-guard-sandbox:1.1.0; si cambias las "
              + "listas, no se vuelve a armar.")
          Button("Preparar") { monitor.prepareSandbox() }
        }
      }
      if let sandboxProblem = monitor.sandboxProblem {
        RowText(name: "No se pudo preparar la imagen", detail: sandboxProblem)
      }
    }
  }

  private func addOwner() {
    let alert = NSAlert()
    alert.messageText = "Agregar dueño"
    alert.informativeText = "Escribe el servidor y el dueño exactos, como «github.com/alguien»."
    let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 280, height: 24))
    field.placeholderString = "github.com/alguien"
    alert.accessoryView = field
    alert.addButton(withTitle: "Agregar")
    alert.addButton(withTitle: "Cancelar")
    guard let window = appWindow() else { return }
    alert.beginSheetModal(for: window) { response in
      if response == .alertFirstButtonReturn {
        monitor.setOwner(field.stringValue.trimmingCharacters(in: .whitespacesAndNewlines), on: true)
      }
    }
  }

  private func engineDetail(_ status: SandboxEngineStatus) -> String {
    if status.engine == .appleContainer {
      return status.version.isEmpty ? "Gratis. macOS te pedirá la contraseña para instalarlo." : "Versión \(status.version)."
    }
    if status.engine == .colima { return "Con una máquina virtual aparte de la que ya usas." }
    return "Muy pronto."
  }


  private var cloneRow: some View {
    Toggle(isOn: Binding(get: { monitor.sandbox.clonePrompt }, set: { monitor.setClonePrompt($0) })) {
      RowText(
        name: "Preguntar antes de cada «git clone»",
        detail: monitor.sandbox.engine == nil
          ? "Necesita un sandbox: se prepara en «Repositorios»."
          : "En tu Terminal: puedes analizarlo antes en el sandbox, clonarlo, confiar siempre en su dueño o cancelar.")
    }
    .disabled(monitor.sandbox.engine == nil)
    .accessibilityLabel("Preguntar antes de cada git clone")
  }

  private var waitRow: some View {
    HStack(spacing: 12) {
      RowText(name: "Esperar antes de instalarlas", detail: waitDetail(monitor.wait))
      Picker(
        "Cuánto esperar antes de instalar una versión nueva",
        selection: Binding(get: { monitor.wait.days }, set: wait.choose)
      ) {
        if monitor.wait.days == nil { Text("Elige un número").tag(Int?.none) }
        ForEach(waitChoices, id: \.self) { Text(verbatim: choiceText($0)).tag(Int?.some($0)) }
      }
      .labelsHidden().fixedSize().disabled(wait.isBusy)
    }
  }

  private func permission(_ row: StateRow, _ page: Page) -> some View {
    StateRowView(row: row) {
      if row.state == .missing {
        PageButton(title: "Abrir Ajustes…", spoken: "Abrir Ajustes de \(row.name)", page: page)
      }
    }
  }

  @ViewBuilder private var version: some View {
    let build = monitor.build
    HStack(spacing: 12) {
      RowText(
        name: versionText(build, monitor.update, now: Date()),
        detail: updates.isInstalling ? (updates.installNote ?? "Instalando…")
          : (updates.installProblem ?? updates.installNote ?? updates.note ?? "Busca una versión nueva cada día. Nunca se instala sola."))
      if let version = monitor.newVersion {
        Button(updates.isInstalling ? "Instalando…" : "Instalar…") { updates.install(version) }
          .disabled(updates.isInstalling)
      }
      Button(updates.isBusy ? "Buscando…" : "Buscar ahora") { updates.search() }.disabled(updates.isBusy)
      Button("Qué cambió") {
        if let event = whatChanged(build, monitor.update) { open(event) } else { show(Page.changelog.url) }
      }
    }
    if let commit = build.commit, let short = build.short {
      HStack(spacing: 12) {
        RowText(name: "Commit \(short)", detail: "El código del que salió lo que tienes instalado.")
        Button("Copiar") { copyToClipboard(commit) }.accessibilityLabel("Copiar el commit completo")
        if let link = build.link {
          Button("Ver en GitHub") { show(link) }.accessibilityLabel("Ver el commit en GitHub")
        }
      }
    }
    HStack(spacing: 12) {
      RowText(name: "Código del proyecto", detail: String(projectAddress.dropFirst("https://".count)))
      PageButton(title: "Abrir en GitHub", spoken: "Abrir el código del proyecto en GitHub", page: .project)
    }
  }
}

/// `spoken` es lo que lee VoiceOver: hay varios con el mismo texto.
struct PageButton: View {
  let title: String
  let spoken: String
  let page: Page

  var body: some View { Button(title) { show(page.url) }.accessibilityLabel(Text(verbatim: spoken)) }
}

/// En el navegador o en los Ajustes de macOS: la app no se conecta a internet. Solo recibe las de `Page` y
/// `Build.link`.
func show(_ url: URL) { NSWorkspace.shared.open(url) }
