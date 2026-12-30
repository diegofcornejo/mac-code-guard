// La ventana de mac-code-guard: la lista de secciones a la izquierda y, a la derecha, la elegida. A cuál va cada clic
// se decide en Sections.swift.

import AppKit
import Combine
import SwiftUI

struct MainView: View {
  @ObservedObject var monitor: Monitor
  @ObservedObject var choice: WindowChoice
  let notifier: Notifier
  let icon: IconSwitch
  @ObservedObject var reminder: SavedReminder  // el número de «Recomendaciones» depende de su casilla
  let log: LogActions
  let watch: WatchActions
  let projects: ProjectActions
  let lists: ListsActions
  let wait: WaitActions
  let updates: UpdateActions
  let repositories: RepoActions
  let showIcon: (Bool) -> Void
  let open: (Destination) -> Void

  var body: some View {
    // Si algo esconde la lista, vuelve: sin ella no se podría cambiar de sección.
    NavigationSplitView(columnVisibility: Binding(get: { .all }, set: { _ in choice.objectWillChange.send() })) {
      list
    } detail: {
      // Sin este mínimo, el alto de un texto largo se calcula en una columna angosta, y toda la ventana se sale de lugar.
      section.frame(minWidth: 0, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity, alignment: .top)
    }
    .alert("¿Preguntar antes de cada «git clone»?", isPresented: Binding(
      get: { monitor.sandboxOffersClonePrompt },
      set: { if !$0 { monitor.answerClonePrompt(false) } }
    )) {
      Button("Activar") { monitor.answerClonePrompt(true) }
      Button("Ahora no", role: .cancel) { monitor.answerClonePrompt(false) }
    } message: {
      Text(verbatim: "Cada clon de un dueño en el que no confías se detiene y te pregunta, en tu Terminal.")
    }
  }

  private var list: some View {
    // Las recomendaciones que faltan, para el número amarillo de la sección. No cambia el ícono ni el estado.
    let pending = pendingRecommendations(
      firewall: monitor.firewall, isOff: reminder.current.isOff, browserWatch: monitor.browserWatch, fda: monitor.fda)
    return List(selection: Binding(get: { choice.section }, set: { if let section = $0 { choice.section = section } })) {
      ForEach(Section.allCases, id: \.self) { section in
        let mark = mark(of: section, monitor.open, monitor.browsers, pending: pending)
        HStack {
          Label(section.name, systemImage: section.symbol)
          Spacer(minLength: 0)
          if let mark { MarkPill(mark: mark) }
        }
        .readsAs(section.name + (mark.map { ", " + $0.spoken } ?? ""))
      }
    }
    .toolbar(removing: .sidebarToggle)
    .safeAreaInset(edge: .bottom) {
      Text(verbatim: monitor.build.line).font(.callout).foregroundStyle(.secondary).textSelection(.enabled)
        .fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity, alignment: .leading).padding(16)
    }
    .navigationSplitViewColumnWidth(200)  // al final: antes de los otros, no hace nada
  }

  @ViewBuilder private var section: some View {
    switch choice.section {
    case .overview:
      OverviewView(monitor: monitor, updates: updates, check: log.check, open: open, showDomains: {
        (choice.part, choice.section) = (.domains, .watch)
      }, showLists: {
        choice.section = .watch
        choice.part = .lists
      })
    case .log: LogView(monitor: monitor, choice: choice.log, actions: log)
    case .watch: WatchView(monitor: monitor, choice: choice, actions: watch, projects: projects, lists: lists)
    case .repositories:
      RepositoriesView(
        monitor: monitor, actions: repositories,
        openSandboxSettings: { (choice.settingsPart, choice.section) = (.sandbox, .settings) },
        find: { monitor.loadSandbox() })
    case .recommendations: RecommendationsView(monitor: monitor, reminder: reminder)
    case .settings:
      SettingsView(monitor: monitor, choice: choice, notifier: notifier, icon: icon, wait: wait, updates: updates,
                   showIcon: showIcon, open: open)
    }
  }
}

private struct MarkPill: View {
  let mark: SectionMark

  var body: some View {
    let tone = Tone.of(mark.level)
    Text(verbatim: mark.text).font(.system(size: 11, weight: .bold)).foregroundStyle(tone.text)
      .padding(.horizontal, 6).padding(.vertical, 1).background(tone.back, in: Capsule())
  }
}

final class MainWindow: NSObject, NSWindowDelegate {
  /// Lo que se pide también desde el menú.
  private(set) lazy var log = LogActions(monitor) { [unowned self] in front($0) }

  private let monitor: Monitor
  private let notifier: Notifier
  private let icon: IconSwitch
  private let reminder: SavedReminder
  private let showIcon: (Bool, NSWindow) -> Void
  private let choice = WindowChoice()
  private lazy var watch = WatchActions(monitor) { [unowned self] in front(.watch) }
  private lazy var projects = ProjectActions(monitor) { [unowned self] in ask($0, $1, in: front(.watch)) }
  private lazy var lists = ListsActions(monitor)
  private lazy var wait = WaitActions(monitor) { [unowned self] title, text, buttons, then in
    ask(title, text, button: buttons.first, other: buttons.last ?? "Cancelar", in: front(.settings), then: then)
  }
  private lazy var updates = UpdateActions(monitor) { [unowned self] title, text, buttons, then in
    ask(title, text, button: buttons.first, other: buttons.last ?? "Cancelar", in: front(choice.section), then: then)
  } restart: {
    // El ícono viejo es esta app: el script lo apaga y carga el nuevo. Va en su propia sesión, porque el `bootout`
    // cierra esta app, y el reinicio sigue aunque ya no esté.
    DispatchQueue.main.asyncAfter(deadline: .now() + 1.0) {
      guard testRoot.isEmpty else { return }
      let place = Place(testRoot: testRoot)
      _ = spawnDetached(restartBarWords(place), environment: place.environment)
      NSApp.terminate(nil)
    }
  }
  private lazy var repositories = RepoActions(monitor)
  private lazy var window = makeWindow()
  private var isOpen = false
  private var wasStopped = false
  private var changes: [AnyCancellable] = []

  /// `showIcon` muestra u oculta el ícono, y pregunta pegado a la ventana.
  init(
    _ monitor: Monitor, _ notifier: Notifier, _ icon: IconSwitch, _ reminder: SavedReminder,
    showIcon: @escaping (Bool, NSWindow) -> Void
  ) {
    (self.monitor, self.notifier, self.icon, self.reminder) = (monitor, notifier, icon, reminder)
    self.showIcon = showIcon
    super.init()
    changes = [
      choice.$section.removeDuplicates().sink { [unowned self] in enter($0) },
      choice.$part.removeDuplicates().sink { [unowned self] in
        if isOpen && $0 == .projects { monitor.loadProjects() }
        if isOpen && $0 == .lists { monitor.loadLists() }
      },
      choice.$section.removeDuplicates().sink { [unowned self] section in
        if isOpen && (section == .repositories || section == .settings) { monitor.loadSandbox() }
      },
    ]
  }

  func show(_ section: Section, event: String? = nil) {
    let window = prepare(section, event: event)
    loadSandboxIfNeeded(section)
    if window.isMiniaturized { window.deminiaturize(nil) }
    window.makeKeyAndOrderFront(nil)
    NSApp.activate(ignoringOtherApps: true)
  }

  func show(_ destination: Destination) { show(destination.section, event: destination.event) }

  private func loadSandboxIfNeeded(_ section: Section) {
    if section == .overview || section == .repositories || section == .settings { monitor.loadSandbox() }
  }

  /// Como la muestra `show`, sin ponerla en la pantalla.
  func prepare(_ section: Section, event: String? = nil) -> NSWindow {
    let wasOpen = isOpen
    isOpen = true
    choice.open(Destination(section: section, event: event), wasOpen: wasOpen)
    if !wasOpen { monitor.loadList() }  // «Estado» dice cuántos dominios hay
    return window
  }

  /// La trae adelante sin cambiar de sección. Cerrada, se abre en esa.
  private func front(_ section: Section) -> NSWindow {
    show(isOpen ? .overview : section)
    return window
  }

  /// Con el teclado: ⌘1 es la primera de la lista.
  @objc func pickSection(_ item: NSMenuItem) {
    if isOpen { choice.section = Section.allCases[item.tag] }
  }

  private func enter(_ section: Section) {
    if isOpen && section == .log { choice.log.scroll = true }  // la tabla es nueva: hay que volver a la fila elegida
    monitor.showsLog = isOpen && section == .log  // puede pesar 5 MB
    if isOpen && section == .watch {
      monitor.loadList()
      if choice.part == .projects { monitor.loadProjects() }
      if choice.part == .lists { monitor.loadLists() }
    }
    if isOpen && section == .recommendations { monitor.lookForFirewall() }
  }

  /// Los eventos llegan después de abrir «Registro»: elige el que se pidió, que puede estar con otro identificador.
  func update() {
    let state = monitor.summary.state, log = choice.log
    let justStopped = state == .stale && !wasStopped
    wasStopped = state == .stale
    guard monitor.showsLog else {
      // Con otra sección a la vista también: al volver a «Registro» se elige otro.
      if justStopped, let event = log.event, findEvent(event, in: monitor.events)?.level == .limpio { log.event = nil }
      return
    }
    let event = pickEvent(
      log.event, in: monitor.events, rows: monitor.rows, open: monitor.open, hidden: monitor.hiddenAlert, state: state,
      justStopped: justStopped)
    if log.event != event { log.event = event }
  }

  func windowWillClose(_ notification: Notification) { (isOpen, monitor.showsLog) = (false, false) }

  private func makeWindow() -> NSWindow {
    let window = NSWindow(
      contentRect: NSRect(x: 0, y: 0, width: 960, height: 640),
      styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView], backing: .buffered,
      defer: true)
    window.title = windowTitle("mac-code-guard")
    window.titleVisibility = testRoot.isEmpty ? .hidden : .visible
    window.titlebarAppearsTransparent = true
    window.isReleasedWhenClosed = false
    window.isRestorable = false
    window.delegate = self
    let host = NSHostingView(rootView: MainView(
      monitor: monitor, choice: choice, notifier: notifier, icon: icon, reminder: reminder, log: log, watch: watch,
      projects: projects, lists: lists, wait: wait, updates: updates, repositories: repositories,
      showIcon: { [unowned self] in showIcon($0, window) }, open: { [unowned self] in show($0) }))
    host.sizingOptions = []  // el tamaño lo eligen la persona y el mínimo
    window.contentView = host
    window.contentMinSize = NSSize(width: 900, height: 560)
    window.center()
    window.setFrameAutosaveName("mac-code-guard")  // desde la segunda vez, el tamaño y el lugar de la anterior
    return window
  }
}
