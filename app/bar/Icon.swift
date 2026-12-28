// El ícono de la barra de menú: un candado, con un dibujo para cada estado.
//
// Son trazos escritos aquí y no archivos: no hay nada que cargar que pueda faltar y dejar la barra sin ícono, y se ven
// nítidos a cualquier tamaño.

import AppKit

extension IconState {
  /// Cada estado tiene otra forma, además de otro color. Sin color, macOS le pone el de la barra.
  func image(_ description: String, size: CGFloat = 18) -> NSImage {
    let tint: NSColor? = switch self {
    case .ok: nil
    case .change: .systemYellow
    case .alert: .systemRed
    case .setup, .stale: .systemOrange
    }
    let image = NSImage(size: NSSize(width: size, height: size), flipped: true) { _ in
      guard let context = NSGraphicsContext.current?.cgContext else { return false }
      context.scaleBy(x: size / 18, y: size / 18)
      (tint ?? .black).set()  // al dibujar, porque cambia con el modo oscuro
      draw(in: context)
      return true
    }
    image.isTemplate = tint == nil
    image.accessibilityDescription = "mac-code-guard: \(description)"
    return image
  }

  /// En 18 × 18, con el cero arriba a la izquierda.
  private func draw(in context: CGContext) {
    switch self {
    case .ok:
      strokePadlock(in: context)
      context.addPath(code)
      context.fillPath()
    case .change:
      strokePadlock(in: context)
      context.addPath(sign)
      context.fillPath()
    case .alert:
      context.addPath(shackle)
      context.setLineWidth(1.5)
      context.strokePath()
      // Relleno, y el signo es un hueco.
      let full = CGRect(x: 1, y: 7, width: 16, height: 10)
      context.addPath(CGPath(roundedRect: full, cornerWidth: 2, cornerHeight: 2, transform: nil))
      context.addPath(sign)
      context.fillPath(using: .evenOdd)
    case .setup:
      strokePadlock(in: context)
      context.clip(to: CGRect(x: 0, y: 12, width: 18, height: 6))
      context.addPath(box)
      context.fillPath()
    case .stale:
      // La raya corta el candado, y a cada lado queda un espacio.
      context.saveGState()
      context.addRect(CGRect(x: 0, y: 0, width: 18, height: 18))
      context.addPath(line(from: CGPoint(x: 1, y: 2.5), to: CGPoint(x: 17, y: 16.5))
        .copy(strokingWithWidth: 4.4, lineCap: .butt, lineJoin: .miter, miterLimit: 4))
      context.clip(using: .evenOdd)
      strokePadlock(in: context)
      context.restoreGState()
      context.addPath(line(from: CGPoint(x: 1.4, y: 2.8), to: CGPoint(x: 16.6, y: 16.2)))
      context.setLineWidth(1.6)
      context.setLineCap(.round)
      context.strokePath()
    }
  }
}

private func strokePadlock(in context: CGContext) {
  context.addPath(shackle)
  context.addPath(box)
  context.setLineWidth(1.5)
  context.strokePath()
}

/// El arco del candado.
private let shackle: CGPath = {
  let path = CGMutablePath()
  path.move(to: CGPoint(x: 5.25, y: 7.5))
  path.addArc(center: CGPoint(x: 9, y: 5.25), radius: 3.75, startAngle: .pi, endAngle: 2 * .pi, clockwise: false)
  path.addLine(to: CGPoint(x: 12.75, y: 7.5))
  return path
}()

/// El cuerpo, por el centro de su borde.
private let box = CGPath(
  roundedRect: CGRect(x: 1.75, y: 7.75, width: 14.5, height: 8.5), cornerWidth: 1.25, cornerHeight: 1.25, transform: nil)

/// `</>`
private let code = polygons([
  [(5.2, 9.75), (3.8, 12), (5.2, 14.25), (6.7, 14.25), (5.3, 12), (6.7, 9.75)],
  [(9.35, 9.75), (7.4, 14.25), (8.65, 14.25), (10.6, 9.75)],
  [(12.8, 9.75), (14.2, 12), (12.8, 14.25), (11.3, 14.25), (12.7, 12), (11.3, 9.75)],
])

/// El signo de exclamación.
private let sign = polygons([
  [(8.1, 9.3), (8.3, 12.5), (9.7, 12.5), (9.9, 9.3)],
  [(8.2, 13.3), (8.2, 14.8), (9.8, 14.8), (9.8, 13.3)],
])

private func polygons(_ shapes: [[(CGFloat, CGFloat)]]) -> CGPath {
  let path = CGMutablePath()
  for shape in shapes {
    path.addLines(between: shape.map { CGPoint(x: $0.0, y: $0.1) })
    path.closeSubpath()
  }
  return path
}

private func line(from start: CGPoint, to end: CGPoint) -> CGPath {
  let path = CGMutablePath()
  path.addLines(between: [start, end])
  return path
}
