// Los avisos en pantalla: las notificaciones de macOS y la ventana de una alerta.

import AppKit
import SwiftUI
import UserNotifications

final class Notifier: NSObject, ObservableObject, UNUserNotificationCenterDelegate {
  /// Con el evento de esa notificación, si es de uno solo.
  var onClick: (String?) -> Void = { _ in }

  /// Falso si están apagadas, la persona no ha respondido o falló la última. nil: todavía no lo dijo macOS.
  @Published private(set) var isAllowed: Bool?
  var isBlocked: Bool { isAllowed == false }

  // La app de prueba no pide permiso ni muestra notificaciones.
  private let center = testRoot.isEmpty ? UNUserNotificationCenter.current() : nil
  private var checked = -Double.infinity

  func start() {
    center?.delegate = self
    center?.requestAuthorization(options: [.alert, .sound]) { _, _ in  // solo pregunta la primera vez
      DispatchQueue.main.async { [self] in
        checked = -.infinity
        checkPermission()
      }
    }
  }

  /// Le pregunta a macOS como máximo una vez por minuto.
  func checkPermission() {
    let time = ProcessInfo.processInfo.systemUptime
    guard time - checked > 60 else { return }
    checked = time
    center?.getNotificationSettings { settings in
      let isAllowed = [.authorized, .provisional].contains(settings.authorizationStatus)
      DispatchQueue.main.async { [self] in if self.isAllowed != isAllowed { self.isAllowed = isAllowed } }
    }
  }

  /// `failed` recibe los que macOS no aceptó.
  func show(_ notices: [Notice], failed: @escaping (Notice) -> Void) {
    for notice in notices {
      let content = UNMutableNotificationContent()
      (content.title, content.body, content.sound) = (notice.title, notice.body, .default)
      if let event = notice.event { content.userInfo = ["event": event] }
      center?.add(UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil)) { error in
        guard error != nil else { return }
        DispatchQueue.main.async { [self] in
          (isAllowed, checked) = (false, ProcessInfo.processInfo.systemUptime)  // en un minuto prueba otra vez
          failed(notice)
        }
      }
    }
  }

  /// También con la app adelante.
  func userNotificationCenter(
    _ center: UNUserNotificationCenter, willPresent notification: UNNotification,
    withCompletionHandler done: @escaping (UNNotificationPresentationOptions) -> Void
  ) { done([.banner, .list, .sound]) }

  func userNotificationCenter(
    _ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
    withCompletionHandler done: @escaping () -> Void
  ) {
    let event = response.notification.request.content.userInfo["event"] as? String
    DispatchQueue.main.async { [self] in onClick(event) }
    done()
  }
}

// --- La ventana de una alerta ---

/// Queda encima de todo hasta que la persona la cierra, y no le quita el teclado a lo que esté escribiendo.
final class AlertWindow {
  var onOpenLog: (String?) -> Void = { _ in }
  private var panel: NSPanel?

  /// Si ya hay una abierta, la pone al día. Sin alertas dice que hay una y que no se puede leer.
  func show(_ alerts: [GuardEvent]) {
    let panel = panel ?? makePanel()
    self.panel = panel
    let view = AlertView(alerts: alerts, now: Date()) { [weak self] in
      self?.close()
    } openLog: { [weak self] in
      self?.close()
      self?.onOpenLog(alerts.first?.id)
    }
    let host = NSHostingView(rootView: view)
    panel.contentView = host
    let wasOpen = panel.isVisible
    panel.setContentSize(host.fittingSize)
    if !wasOpen { panel.center() }
    panel.orderFrontRegardless()
  }

  private func close() {
    panel?.close()
    panel = nil
  }

  private func makePanel() -> NSPanel {
    let panel = NSPanel(contentRect: .zero, styleMask: [.titled, .nonactivatingPanel], backing: .buffered, defer: true)
    panel.title = windowTitle("Alerta de mac-code-guard")
    panel.level = .floating
    panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
    panel.hidesOnDeactivate = false
    panel.worksWhenModal = true  // responde también mientras la app espera en otro cuadro
    panel.isReleasedWhenClosed = false
    return panel
  }
}

struct AlertView: View {
  let alerts: [GuardEvent]
  let now: Date
  let close: () -> Void
  let openLog: () -> Void

  var body: some View {
    VStack(alignment: .leading, spacing: 14) {
      HStack(spacing: 12) {
        // SwiftUI guarda el dibujo: con el color puesto aquí, cambia si la Mac pasa al modo oscuro con la ventana abierta.
        Image(nsImage: IconState.alert.image("alerta", size: 39)).renderingMode(.template).foregroundStyle(.red)
          .accessibilityHidden(true)  // el título ya lo dice
        Text(verbatim: alerts.count < 2 ? "Hay una alerta sin revisar" : "Hay \(alerts.count) alertas sin revisar")
          .font(.title3.bold())
      }
      if alerts.isEmpty { Text("No se pudo leer su detalle. Abre el registro.") }
      ForEach(alerts.prefix(3)) { alert in
        VStack(alignment: .leading, spacing: 4) {
          Text(verbatim: oneLine(alert.title, 300)).font(.headline).lineLimit(3)
          Text(verbatim: "\(when(alert.shown, now: now)) · \(alert.place)").font(.callout).foregroundStyle(.secondary)
          if let action = alert.action, !action.isEmpty {
            ActionBox(text: oneLine(action, 500), level: .alerta).lineLimit(6)
          }
        }
      }
      if alerts.count > 3 {
        Text(verbatim: "Y \(alerts.count - 3) más en el registro.").foregroundStyle(.secondary)
      }
      HStack {
        Spacer()
        Button("Cerrar", action: close)
        Button("Ver registro", action: openLog).buttonStyle(.borderedProminent)
      }
    }
    .fixedSize(horizontal: false, vertical: true)
    .padding(20)
    .frame(width: 480)
  }
}
