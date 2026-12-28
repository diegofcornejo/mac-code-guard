// Las preguntas y los problemas que la app le muestra a la persona.

import AppKit

/// Una pregunta o un problema. Va pegado a la ventana o, sin ella, suelto. `then` recibe si la persona siguió. `other` es
/// el segundo botón, y solo sale si hay un primero.
///
/// Nunca es modal (`runModal`): detendría la app hasta que la persona responda, y una alerta que llegue mientras tanto
/// no se avisaría.
func ask(_ title: String, _ text: String, button: String? = nil, other: String = "Cancelar", danger: Bool = false,
  field: NSTextField? = nil, in window: NSWindow?, then: @escaping (Bool) -> Void = { _ in }
) {
  let alert = NSAlert()
  (alert.messageText, alert.informativeText, alert.accessoryView) = (title, text, field)
  alert.addButton(withTitle: button ?? "Entendido").hasDestructiveAction = danger
  if button != nil { alert.addButton(withTitle: other).keyEquivalent = "\u{1b}" }
  if danger { alert.buttons[0].keyEquivalent = "" }  // Intro no borra nada
  if let field { alert.window.initialFirstResponder = field }
  if let window {
    alert.beginSheetModal(for: window) { then($0 == .alertFirstButtonReturn) }
  } else {
    LooseAlert.show(alert, then)
  }
}

/// Un cuadro que no va pegado a ninguna ventana. Hay uno a la vez.
private final class LooseAlert: NSObject {
  private static var current: LooseAlert?
  private let alert: NSAlert
  private let then: (Bool) -> Void

  private init(_ alert: NSAlert, _ then: @escaping (Bool) -> Void) { (self.alert, self.then) = (alert, then) }

  static func show(_ alert: NSAlert, _ then: @escaping (Bool) -> Void) {
    current?.alert.window.close()
    let new = LooseAlert(alert, then)
    current = new
    for button in alert.buttons { (button.target, button.action) = (new, #selector(answer)) }
    alert.layout()
    alert.window.center()
    alert.window.makeKeyAndOrderFront(nil)
    NSApp.activate(ignoringOtherApps: true)
  }

  @objc private func answer(_ button: NSButton) {
    alert.window.close()
    LooseAlert.current = nil
    then(button === alert.buttons[0])
  }
}
