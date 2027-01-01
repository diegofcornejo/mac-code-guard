// El ícono de la barra de menú y sus avisos. Es lo único que la persona ve de mac-code-guard, y no tiene ningún
// permiso especial: lee lo que escribe la vigilancia (Monitor.swift) y decide qué mostrar (Model.swift).

import AppKit
import Combine

// Antes de nada: quien abrió la app pudo dejarle variables, y argumentos que macOS lee como preferencias.
let place = Place(testRoot: testRoot)
cleanEnvironment(place)
UserDefaults.standard.setVolatileDomain([:], forName: UserDefaults.argumentDomain)

final class BarApp: NSObject, NSApplicationDelegate, NSMenuDelegate {
  private let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
  private let monitor = Monitor(place: place)
  private let notifier = Notifier()
  private let alertWindow = AlertWindow()
  private let iconSwitch = IconSwitch(isOn: !UserDefaults.standard.bool(forKey: "hidden"))
  private lazy var window = MainWindow(monitor, notifier, iconSwitch, reminder) { [unowned self] shows, window in
    if shows { setHidden(false) } else { hideIcon(in: window) }
  }

  private let settings = UserDefaults.standard
  private var announcer = Announcer(saved: UserDefaults.standard.stringArray(forKey: "seen") ?? []) {
    didSet { if announcer.saved != oldValue.saved { settings.set(announcer.saved, forKey: "seen") } }
  }
  private let reminder = SavedReminder(Reminder(
    saved: UserDefaults.standard.object(forKey: "recommendNext"),
    isOff: UserDefaults.standard.bool(forKey: "recommendOff"))
  ) {
    UserDefaults.standard.set($0.next, forKey: "recommendNext")
    UserDefaults.standard.set($0.isOff, forKey: "recommendOff")
  }
  private var isHidden = UserDefaults.standard.bool(forKey: "hidden")
  private var drawn: Summary?
  private var iconAsked = Asked(), windowAsked = Asked()
  private var activity: NSObjectProtocol?

  func applicationDidFinishLaunching(_ notification: Notification) {
    // Sin esto, macOS duerme una app sin ventanas y una alerta podría tardar.
    activity = ProcessInfo.processInfo.beginActivity(
      options: .userInitiatedAllowingIdleSystemSleep, reason: "Avisar de alertas")
    NSApp.mainMenu = editingMenu()
    let menu = NSMenu()
    menu.autoenablesItems = false
    menu.delegate = self
    item.menu = menu
    item.isVisible = !isHidden
    notifier.onClick = { [unowned self] in window.show(destination(ofEvent: $0)) }
    alertWindow.onOpenLog = { [unowned self] in window.show(destination(ofEvent: $0)) }
    monitor.onTick = { [unowned self] in draw() }
    monitor.onRead = { [unowned self] in announce($0) }
    notifier.start()
    monitor.start()
  }

  // --- El ícono ---

  private func draw() {
    let summary = monitor.summary
    item.isVisible = showsIcon(hidden: isHidden, summary.state)
    guard summary != drawn else { return }
    drawn = summary
    item.button?.image = summary.state.image(summary.message)
    item.button?.toolTip = "mac-code-guard: \(summary.message)"
  }

  /// `window`: donde está el interruptor. nil desde el menú, y entonces la pregunta va suelta.
  private func hideIcon(in window: NSWindow? = nil) {
    if window != nil { iconSwitch.isOn = false }  // se movió: vuelve si la persona cancela
    ask(
      "¿Ocultar el ícono?", "La vigilancia y los avisos siguen. El ícono vuelve solo si hay una alerta o si la "
        + "vigilancia se detiene. Para verlo antes, escribe «mac-code-guard --show-icon» en la Terminal.",
      button: "Ocultar", in: window
    ) { [self] follows in
      if follows { setHidden(true) } else { iconSwitch.isOn = !isHidden }
    }
  }

  private func setHidden(_ hidden: Bool) {
    isHidden = hidden
    settings.set(hidden, forKey: "hidden")
    iconSwitch.isOn = !hidden
    draw()
  }

  // --- Los avisos ---

  private func announce(_ requests: Requests) {
    if iconAsked.isNew(requests.icon) {
      setHidden(false)
      monitor.perform(.forgetShowIcon)
    }
    if windowAsked.isNew(requests.window) {
      window.show(Destination(section: .overview))
      monitor.perform(.forgetShowWindow)
    }

    notifier.checkPermission()
    let news = announcer.news(
      monitor.open, state: monitor.summary.state, newVersion: monitor.newVersion, hidden: monitor.hiddenAlert,
      canNotify: !notifier.isBlocked)
    notifier.show(news.notices) { [self] in announcer.forget($0) }
    if news.hasAlert { alertWindow.show(news.alerts) }
    let advice = reminder.update {  // mientras no se sabe si macOS muestra notificaciones, espera
      $0.notice(
        monitor.summary.state, open: monitor.open, others: news.notices, firewall: monitor.firewall,
        canNotify: notifier.isAllowed == true, now: Date())
    }
    if let advice { notifier.show([advice]) { [self] _ in reminder.update { $0.failed(now: Date()) } } }
    window.update()
  }

  // --- El menú ---

  func menuNeedsUpdate(_ menu: NSMenu) {
    menu.removeAllItems()
    let lines = menuLines(
      monitor.summary, open: monitor.open, update: monitor.update, check: monitor.check, advice: monitor.advice,
      canNotify: !notifier.isBlocked)
    for line in lines {
      switch line {
      case .separator: menu.addItem(.separator())
      case .text(let title): menu.addItem(withTitle: title, action: nil, keyEquivalent: "").isEnabled = false
      case .item(let title, let action):
        let item = menu.addItem(withTitle: title, action: #selector(choose), keyEquivalent: "")
        (item.target, item.representedObject) = (self, action)
      }
    }
  }

  @objc private func choose(_ sender: NSMenuItem) {
    guard let action = sender.representedObject as? MenuAction else { return }
    if let destination = destination(of: action) { return window.show(destination) }
    switch action {
    case .check: window.log.check()
    case .checkUpdate: window.log.checkUpdate()
    case .review(let items): window.log.review(items)
    case .hideIcon: hideIcon()
    case .open, .showEvent, .showUpdate, .uninstall: break  // abren la ventana
    }
  }

  /// No se ve, porque la app no está en el Dock, pero sin él no se puede copiar, pegar, cerrar ni cambiar de sección
  /// con el teclado.
  private func editingMenu() -> NSMenu {
    let edit = NSMenu(title: "Edición"), main = NSMenu()
    edit.addItem(withTitle: "Cortar", action: #selector(NSText.cut), keyEquivalent: "x")
    edit.addItem(withTitle: "Copiar", action: #selector(NSText.copy), keyEquivalent: "c")
    edit.addItem(withTitle: "Pegar", action: #selector(NSText.paste), keyEquivalent: "v")
    edit.addItem(withTitle: "Seleccionar todo", action: #selector(NSText.selectAll), keyEquivalent: "a")
    edit.addItem(withTitle: "Cerrar ventana", action: #selector(NSWindow.performClose), keyEquivalent: "w")
    for (index, section) in Section.allCases.enumerated() {
      let item = edit.addItem(
        withTitle: section.name, action: #selector(MainWindow.pickSection), keyEquivalent: "\(index + 1)")
      (item.target, item.tag) = (window, index)
    }
    main.addItem(withTitle: "", action: nil, keyEquivalent: "").submenu = edit
    return main
  }
}

let app = NSApplication.shared
let delegate = BarApp()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
