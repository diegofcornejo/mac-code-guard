// Lo que dice «Recomendaciones» y cuándo se recuerda LuLu. Tampoco usa la pantalla.
//
// El recordatorio es de la app y no de la vigilancia: no es un aviso, no cambia el color del ícono y no se escribe en el
// registro.

import Foundation

// --- LuLu ---

/// La tarjeta. Lo que va entre ` es el nombre de un programa.
let luluAdvice = (
  name: "LuLu, un cortafuegos gratis",
  text: "Te pregunta cuando un programa quiere conectarse a internet. mac-code-guard solo reconoce los servidores malos "
    + "que ya se conocen, así que se complementan. Es un proyecto aparte, de Objective-See.",
  steps: [
    "Desmarca «Allow Installed Programs»: con ella, `node` puede salir sin que te pregunte.",
    "Cuando pregunte por `node` o `python`, permite solo esa dirección, no el programa entero.",
    "LuLu no sabe si un servidor es malo: eso lo decides tú.",
  ]
)

/// Los programas que preguntan antes de dejar salir una conexión.
enum Firewall {
  case unknown, none, lulu, littleSnitch  // `unknown`: todavía no se sabe

  /// Lo que se dice en lugar de la casilla. nil: no se sabe de ninguno, y va la casilla.
  var note: String? {
    switch self {
    case .unknown, .none: return nil
    case .lulu: return "Ya lo tienes"
    case .littleSnitch: return "Ya tienes Little Snitch, que hace lo mismo"
    }
  }
}

/// El que está instalado, que no quiere decir encendido. Con los dos, Little Snitch: con él sobran los consejos de LuLu.
func findFirewall(in place: Place) -> Firewall {
  func isThere(_ name: String) -> Bool { place.applications.contains { !stamp("\($0)/\(name).app").isEmpty } }
  return isThere("Little Snitch") ? .littleSnitch : isThere("LuLu") ? .lulu : .none
}

// --- El recordatorio ---

/// El identificador de su notificación. El clic abre «Recomendaciones».
let recommendationsId = ours + "recommendations"

struct Reminder: Equatable {
  var next: Date?  // nil: nunca se ha contado
  var isOff: Bool  // la casilla «No me interesa, no me lo recuerdes»

  /// El aviso, si ya toca y nada lo impide. Si toca y no se puede, espera a que se pueda.
  mutating func notice(
    _ state: IconState, open: OpenList, others: [Notice], firewall: Firewall, canNotify: Bool, now: Date
  ) -> Notice? {
    // El primero se cuenta desde el primer .ok, que demuestra que la instalación terminó. Los demás estados pueden salir
    // antes: la app se abre cuando la vigilancia todavía no dice nada, y un aviso puede aparecer en el último paso.
    guard state == .ok || next != nil && state != .setup else { return nil }
    let last = now.addingTimeInterval(Reminder.month)
    // Más lejos no puede estar: es una dañada, o el reloj estaba mal. Escrito así, también corrige la que no es un número.
    var date = next.map { $0 < last ? $0 : last } ?? now.addingTimeInterval(Reminder.day)
    // Con uno instalado siempre faltan unos 30 días, para que no salga apenas se borre o mientras se actualiza. Se mueve
    // una vez al día, y no en cada lectura.
    if firewall.note != nil && date < last.addingTimeInterval(-Reminder.day) { date = last }
    next = date
    guard date <= now, !isOff else { return nil }
    guard others.isEmpty else {  // no sale justo después de otro aviso
      next = now.addingTimeInterval(Reminder.day)
      return nil
    }
    guard canNotify, state == .ok, open.waiting.isEmpty, firewall != .unknown else { return nil }
    next = last
    return Notice(
      title: "Una recomendación: LuLu",
      body: "Te pregunta antes de que un programa se conecte a internet. Mira por qué, o di que no te interesa.",
      event: recommendationsId)
  }

  /// macOS no lo mostró.
  mutating func failed(now: Date) { next = now.addingTimeInterval(Reminder.day) }

  /// La casilla.
  mutating func turn(off: Bool, now: Date) {
    isOff = off
    if !off { next = now.addingTimeInterval(Reminder.month) }
  }

  private static let day = 86400.0, month = 30 * day
}

extension Reminder {
  /// Con lo que hay en los ajustes de la app, que cualquier programa puede cambiar. Lo que no es una fecha vale como una
  /// muy lejana, que se corrige al usarla.
  init(saved: Any?, isOff: Bool) { self.init(next: saved.map { $0 as? Date ?? .distantFuture }, isOff: isOff) }
}

// --- El navegador ---

let browserAdvice = [
  "Deja apagado el modo desarrollador de las extensiones. Enciéndelo solo mientras lo usas.",
  "Nunca cargues una extensión desde una carpeta porque te lo pide un repositorio, una prueba técnica o una entrevista.",
  "Mira de vez en cuando la lista de extensiones y quita las que no usas.",
]

/// Lo que dice la tarjeta «Cuida tu navegador» con la opción apagada.
let browserWatchOffText = "Revisa las extensiones y el modo desarrollador de tus navegadores. "
  + "Con la opción apagada no se lee ningún navegador."

/// Lo que dice con la opción encendida si falta el Acceso total al disco, antes del paso a paso.
let browserWatchPermissionText = "Para leer los navegadores necesita el Acceso total al disco, y la app no puede darlo "
  + "sola: se da en Ajustes del Sistema."

/// Lo que la tarjeta muestra sobre la opción, aparte de los consejos. Nunca cambia el ícono ni el estado de la app.
struct BrowserWatchTexts: Equatable {
  /// La línea corta de la opción. nil: con el permiso solo van las filas de los navegadores.
  var note: String?
  /// El paso a paso para dar el permiso. Vacío si no hace falta.
  var steps: [String]
  /// Si van el botón de Ajustes y el de volver a comprobar: solo sin el permiso, que es lo único que se da ahí.
  var buttons: Bool
  /// Si van las filas de los navegadores: solo encendida y con el permiso. Apagada no se muestran, ni siquiera viejas.
  var rows: Bool
}

func browserWatchTexts(_ card: BrowserWatchCard) -> BrowserWatchTexts {
  switch card {
  case .off: return BrowserWatchTexts(note: browserWatchOffText, steps: [], buttons: false, rows: false)
  case .on: return BrowserWatchTexts(note: nil, steps: [], buttons: false, rows: true)
  case .needsPermission:
    return BrowserWatchTexts(note: browserWatchPermissionText, steps: browserWatchSteps, buttons: true, rows: false)
  }
}

// --- Lo que falta ---

/// Cuántas recomendaciones quedan por resolver: LuLu, si no hay LuLu ni Little Snitch y la persona no marcó «No me
/// interesa», y la opción «Vigilar tu navegador», si no está encendida con su permiso. Solo alimenta el número amarillo
/// de la sección: ni el ícono ni el estado de la app dependen de esto.
func pendingRecommendations(firewall: Firewall, isOff: Bool, browserWatch: Bool, fda: Bool?) -> Int {
  // Sin saber si hay un cortafuegos, la recomendación sigue pendiente: no se da por hecho que lo tenga.
  let lulu = firewall.note == nil && !isOff
  return (lulu ? 1 : 0) + (browserWatchCard(browserWatch: browserWatch, fda: fda) == .on ? 0 : 1)
}
