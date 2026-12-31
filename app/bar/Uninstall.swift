// Desinstalar desde la ventana. Aquí solo se confirma y se abre la Terminal: las preguntas, y todo lo que se quita, están en
// install/uninstall.zsh. En la Terminal, además, `sudo` acepta la huella; el cuadro que pide esta app, solo la contraseña.

import AppKit

final class UninstallActions: ObservableObject {
  @Published private(set) var isBusy = false  // con la pregunta a la vista, o mientras se abre la Terminal
  private let monitor: Monitor
  private let copy: (String) -> Void
  private let open: (String, @escaping (Bool) -> Void) -> Void
  private let ask: WaitActions.Ask

  /// `copy` es copyToClipboard y `open` es openInTerminal, menos en las pruebas.
  init(
    _ monitor: Monitor, copy: @escaping (String) -> Void = copyToClipboard,
    open: @escaping (String, @escaping (Bool) -> Void) -> Void = openInTerminal, ask: @escaping WaitActions.Ask
  ) {
    (self.monitor, self.copy, self.open, self.ask) = (monitor, copy, open, ask)
  }

  func start() {
    guard !isBusy, canUninstall() else { return }
    isBusy = true
    ask("Desinstalar mac-code-guard",
        "Se abrirá la Terminal, donde eliges si dejas las protecciones de npm, pnpm, bun y yarn. Se borran el registro y tu lista de dominios y archivos.",
        ["Abrir la Terminal", "Cancelar"]) { [self] yes in
      guard yes, canUninstall() else {  // pudo aparecer una alerta con la pregunta a la vista
        isBusy = false
        return
      }
      open(monitor.place.uninstaller) { [self] opened in
        isBusy = false
        if !opened { showCommand() }
      }
    }
  }

  private func canUninstall() -> Bool {
    guard monitor.hasUnresolvedAlert else { return true }
    ask("No se puede desinstalar",
        "Hay una alerta sin resolver, y desinstalar borra el registro de lo que pasó. Atiéndela antes.", []) { _ in }
    return false
  }

  private func showCommand() {
    let command = "zsh \"\(monitor.place.code)/install/uninstall.zsh\""
    ask("No se pudo abrir la Terminal", "Ábrela tú y pega esto:\n\n\(command)", ["Copiar", "Cerrar"]) { [self] in
      if $0 { copy(command) }
    }
  }
}

/// Con la Terminal de Apple, aunque la persona use otra. Abre un archivo y no la controla: no hace falta el permiso de
/// Automatización. `then` recibe si se abrió.
///
/// La app de prueba no abre nada, y no lo da por un fallo: el comando que mostraría quita lo que está instalado de verdad.
func openInTerminal(_ path: String, then: @escaping (Bool) -> Void) {
  guard testRoot.isEmpty else { return then(true) }
  let terminal = URL(fileURLWithPath: "/System/Applications/Utilities/Terminal.app")
  NSWorkspace.shared.open(
    [URL(fileURLWithPath: path)], withApplicationAt: terminal, configuration: NSWorkspace.OpenConfiguration()
  ) { _, error in
    DispatchQueue.main.async { then(error == nil) }
  }
}
