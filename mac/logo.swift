import AppKit

let d = CommandLine.arguments[1]
for n in [16, 32, 128, 256, 512] {
  for scale in [1, 2] {
    let size = n * scale / 2
    let pic = NSImage(size: NSSize(width: size, height: size))
    pic.lockFocus()
    let t = NSAffineTransform()
    t.scale(by: CGFloat(size) / 512.0)
    t.concat()
    let box = NSBezierPath(
      roundedRect: NSRect(x: 29, y: 29, width: 454, height: 454), xRadius: 108, yRadius: 108)
    NSGradient(
      starting: NSColor(srgbRed: 0.16, green: 0.23, blue: 0.32, alpha: 1),
      ending: NSColor(srgbRed: 0.045, green: 0.075, blue: 0.12, alpha: 1))!.draw(
        in: box, angle: 300)
    for k in 0...1 {
      let rect = NSRect(x: 92 + 108 * k, y: 205 - 100 * k, width: 220, height: 208)
      let b = NSBezierPath(roundedRect: rect, xRadius: 86, yRadius: 86)
      b.lineWidth = 38
      (k == 0 ? NSColor(srgbRed: 0.44, green: 0.91, blue: 0.76, alpha: 1) : NSColor.white)
        .setStroke()
      b.stroke()
    }
    pic.unlockFocus()
    let name = "icon_\(n)x\(n)" + (scale == 2 ? "@2x" : "") + ".png"
    let bmp = NSBitmapImageRep(data: pic.tiffRepresentation!)!
    try! bmp.representation(using: .png, properties: [:])!.write(
      to: URL(fileURLWithPath: d + "/" + name))
  }
}
