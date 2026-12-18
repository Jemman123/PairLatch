import AppKit
import Foundation
import SwiftUI

let inbox = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(
  "PairLatch Exchange")
let controls = inbox.appendingPathComponent(".pairlatch")
let mine = controls.appendingPathComponent("mac.json")
let peer = controls.appendingPathComponent("windows.json")
var clockNow: Int { Int(Date().timeIntervalSince1970) }
let mint = Color(red: 0.41, green: 0.89, blue: 0.76)
let muted = Color(red: 0.66, green: 0.74, blue: 0.83)
let base = Color(red: 0.065, green: 0.097, blue: 0.145)
let card = Color(red: 0.108, green: 0.158, blue: 0.222)

struct Record: Codable, Equatable {
  var version = 1
  var action = "off"
  var id = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
  var target = ""
  var prior = ""
  var at = clockNow
  var live = clockNow

  func valid() -> Bool {
    func token(_ s: String) -> Bool {
      s.utf8.count == 32 && s.utf8.allSatisfy { (48...57).contains($0) || (97...102).contains($0) }
    }
    return version == 1 && token(id) && ["off", "ask", "yes"].contains(action)
      && (action == "off" ? target.isEmpty : token(target))
      && (action == "yes" ? token(prior) : prior.isEmpty) && at > 0 && at < 100_000_000_000
      && live > 0 && live < 100_000_000_000
  }
  static func load(_ url: URL) -> Record? {
    guard
      let meta = try? url.resourceValues(forKeys: [
        .isRegularFileKey, .isSymbolicLinkKey, .fileSizeKey,
      ]),
      meta.isRegularFile == true, meta.isSymbolicLink != true, (meta.fileSize ?? 2048) <= 1024,
      let data = try? Data(contentsOf: url),
      let v = try? JSONDecoder().decode(Record.self, from: data), v.valid()
    else { return nil }
    return v
  }
  func store() throws {
    try JSONEncoder().encode(self).write(to: mine, options: .atomic)
  }
  func agrees(_ b: Record) -> Bool {
    action == "ask" && b.action == "yes" && b.prior == target && b.target == id
      && (-15..<300).contains(b.at - at)
  }
  func asks(_ b: Record, _ t: Int) -> Bool {
    action == "ask" && target == b.id && (-15..<300).contains(t - at)
  }
}
enum Mode { case offline, off, waiting, incoming, on }
func mode(_ a: Record, _ b: Record?, _ t: Int) -> Mode {
  guard let b = b, a.valid(), b.valid(), (-15..<35).contains(t - a.live),
    (-15..<35).contains(t - b.live)
  else { return .offline }
  if a.agrees(b) || b.agrees(a) { return .on }
  if a.asks(b, t) { return .waiting }
  if b.asks(a, t) { return .incoming }
  return .off
}
class Exchange: ObservableObject {
  @Published var current = Mode.offline
  @Published var remaining = 0
  @Published var hasIntent = false
  @Published var error = false
  var pair = ""
  var shown = ""
  var popup: (() -> Void)?
  func refresh() {
    if FileManager.default.fileExists(atPath: unpaired.path) {
      current = .offline
      hasIntent = false
      return
    }
    var a = Record.load(mine) ?? Record()
    let t = clockNow
    if t - a.live >= 8 || a.live > t || Record.load(mine) == nil {
      a.live = t
      do {
        try a.store()
        error = false
      } catch {
        self.error = true
        current = .offline
        return
      }
    }
    let b = Record.load(peer)
    pair = a.id + (b?.id ?? "")
    hasIntent = a.action != "off"
    current = mode(a, b, t)
    if current == .waiting || current == .incoming {
      remaining = max(0, 300 - t + (current == .waiting ? a.at : (b?.at ?? 0)))
    }
    if current == .incoming && pair != shown {
      shown = pair
      popup?()
    }
  }
  func stop() {
    do {
      try Record().store()
      error = false
      refresh()
    } catch { self.error = true }
  }
  func unpair() throws {
    try Record().store()
    try Data().write(to: unpaired, options: .atomic)
    refresh()
  }
  func request(_ accept: Bool) {
    guard let a = Record.load(mine), let b = Record.load(peer), pair == a.id + b.id,
      mode(a, b, clockNow) == (accept ? Mode.incoming : Mode.off)
    else {
      refresh()
      return
    }
    let next = Record(action: accept ? "yes" : "ask", target: b.id, prior: accept ? a.id : "")
    do {
      try next.store()
      error = false
      refresh()
    } catch { self.error = true }
  }
  func toggle() {
    switch current {
    case .off: request(false)
    case .incoming: request(true)
    case .on, .waiting: stop()
    case .offline: if hasIntent { stop() }
    }
  }
  var heading: String {
    switch current {
    case .on: return "Sync is on"
    case .off: return "Transfers are off"
    case .incoming: return "PC requested sync"
    case .waiting: return "Waiting for the PC"
    case .offline: return "Waiting for a connection"
    }
  }
  var detail: String {
    switch current {
    case .on:
      return
        "New files and notes move both ways. Either device can turn off sync. Existing files stay in place."
    case .off:
      return "Switch on to ask the PC to sync. Nothing moves until someone accepts on the PC."
    case .incoming:
      return
        "Accept to send and receive all queued and future files until either device turns off sync."
    case .waiting: return "Accept on the PC to start sharing. You can cancel the request here."
    case .offline:
      return hasIntent
        ? "Transfers are paused. Turn off to revoke approval before reconnecting."
        : "Transfers are off. Both computers must be awake and reachable to request sync."
    }
  }
}
struct Panel: View {
  @ObservedObject var model: Exchange
  @State private var setup = false
  func device(_ icon: String, _ label: String) -> some View {
    VStack(spacing: 7) {
      Image(systemName: icon).font(.system(size: 29))
      Text(label).font(.system(size: 13, weight: .semibold))
    }.frame(width: 85)
  }
  func folder(_ title: String, _ path: String) -> some View {
    Button {
      NSWorkspace.shared.open(inbox.appendingPathComponent(path))
    } label: {
      Label(title, systemImage: "folder").frame(maxWidth: .infinity).padding(.vertical, 10)
        .background(card).cornerRadius(10)
    }.buttonStyle(.plain)
  }
  var body: some View {
    let m = model.current
    VStack(alignment: .leading, spacing: 17) {
      HStack {
        Image(
          nsImage: NSImage(
            contentsOfFile: Bundle.main.path(forResource: "PairLatch", ofType: "icns") ?? "")
            ?? NSApp.applicationIconImage
        ).resizable().frame(width: 37, height: 37)
        Text("PairLatch").font(.system(size: 21, weight: .bold))
        Spacer()
        Circle().fill(m == .offline ? muted : mint).frame(width: 8, height: 8)
        Text(m == .offline ? "PC offline" : "PC connected").font(.system(size: 13)).foregroundStyle(
          muted)
      }
      HStack {
        device("laptopcomputer", "This Mac")
        Rectangle().frame(height: 1).foregroundStyle(muted.opacity(0.4))
        Image(
          systemName: m == .on
            ? "arrow.left.arrow.right.circle.fill"
            : (m == .incoming || m == .waiting ? "clock.fill" : "pause.circle")
        ).font(.system(size: 30)).foregroundStyle(m == .on ? mint : muted)
        Rectangle().frame(height: 1).foregroundStyle(muted.opacity(0.4))
        device("desktopcomputer", "PC")
      }.padding(18).background(card).cornerRadius(14)
      HStack {
        Text(model.heading).font(.system(size: 23, weight: .bold))
        Spacer()
        Toggle(
          "Sync",
          isOn: Binding(
            get: { m == .on || m == .waiting || (m == .offline && model.hasIntent) },
            set: { _ in model.toggle() })
        )
        .labelsHidden().toggleStyle(.switch).controlSize(.large).tint(
          m == .waiting ? .orange : mint
        )
        .disabled(m == .offline && !model.hasIntent).accessibilityLabel(
          m == .incoming ? "Accept sync" : "Sync")
      }
      Text(model.detail).font(.system(size: 15)).foregroundStyle(muted).frame(
        maxWidth: .infinity, minHeight: 42, alignment: .topLeading
      ).fixedSize(horizontal: false, vertical: true)
      HStack(spacing: 12) {
        if m == .incoming {
          Button {
            model.stop()
          } label: {
            Text("Decline").padding(.horizontal, 25).frame(height: 42).background(card)
              .cornerRadius(10)
          }.buttonStyle(.plain)
        }
        let label =
          m == .on
          ? "Turn off sync"
          : (m == .incoming
            ? "Accept and sync"
            : (m == .waiting
              ? "Cancel request"
              : (m == .off
                ? "Request sync" : (model.hasIntent ? "Turn off locally" : "Waiting for PC"))))
        Button {
          model.toggle()
        } label: {
          Text(label).font(.system(size: 15, weight: .semibold)).frame(
            maxWidth: .infinity, minHeight: 42
          ).foregroundStyle(base).background(
            m == .on
              ? Color(red: 1, green: 0.65, blue: 0.57) : (m == .waiting ? Color.orange : mint)
          ).cornerRadius(10)
        }.buttonStyle(.plain).disabled(m == .offline && !model.hasIntent)
      }
      Text(
        model.error
          ? "Could not save. Check your exchange folder."
          : ((m == .waiting || m == .incoming)
            ? String(
              format: "Request expires in %d:%02d", model.remaining / 60, model.remaining % 60)
            : "Private SFTP   /   Close to keep PairLatch in the menu bar")
      ).foregroundStyle(model.error ? Color.red : muted).font(.system(size: 12))
      HStack(spacing: 12) {
        folder("Open outbox", "To-Windows")
        folder("Open inbox", "To-Mac")
      }
      Button("Setup and diagnostics") { setup = true }
    }.padding(25).frame(width: 484).background(base).foregroundStyle(.white).preferredColorScheme(
      .dark).sheet(isPresented: $setup) { SetupPanel(model: model) }
  }
}
class Delegate: NSObject, NSApplicationDelegate, NSWindowDelegate {
  let model = Exchange()
  var window: NSWindow!
  var tray: NSStatusItem!
  var timer: Timer!
  @objc func present() {
    NSApp.activate(ignoringOtherApps: true)
    window.makeKeyAndOrderFront(nil)
  }
  func applicationDidFinishLaunching(_ n: Notification) {
    do {
      for path in [
        inbox, controls, inbox.appendingPathComponent("To-Mac"),
        inbox.appendingPathComponent("To-Windows"),
      ] {
        try FileManager.default.createDirectory(
          at: path, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        let info = try path.resourceValues(forKeys: [.isDirectoryKey, .isSymbolicLinkKey])
        guard info.isDirectory == true, info.isSymbolicLink != true else {
          throw CocoaError(.fileWriteNoPermission)
        }
      }
    } catch {
      let alert = NSAlert()
      alert.messageText = "Check your PairLatch Exchange folders"
      alert.informativeText =
        "PairLatch needs writable folders in your home directory. Links are unsupported."
      alert.runModal()
      NSApp.terminate(nil)
      return
    }
    window = NSWindow(contentViewController: NSHostingController(rootView: Panel(model: model)))
    window.title = "PairLatch"
    window.styleMask = [.titled, .closable, .miniaturizable]
    window.isReleasedWhenClosed = false
    window.appearance = NSAppearance(named: .darkAqua)
    window.center()
    tray = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    let menu = NSMenu()
    menu.addItem(withTitle: "Open PairLatch", action: #selector(present), keyEquivalent: "")
      .target = self
    menu.addItem(withTitle: "Turn off sync", action: #selector(turnOff), keyEquivalent: "").target =
      self
    menu.addItem(.separator())
    menu.addItem(
      withTitle: "Quit PairLatch", action: #selector(NSApplication.terminate(_:)),
      keyEquivalent: "q")
    tray.menu = menu
    model.popup = { [weak self] in self?.present() }
    update()
    timer = Timer.scheduledTimer(withTimeInterval: 0.8, repeats: true) { [weak self] _ in
      self?.update()
    }
    if !CommandLine.arguments.contains("--background") { present() }
  }
  @objc func turnOff() {
    model.stop()
    update()
  }
  func update() {
    model.refresh()
    let system =
      model.current == .on
      ? "arrow.left.arrow.right.circle.fill"
      : (model.current == .incoming ? "bell.badge.fill" : "link")
    tray.button?.image = NSImage(systemSymbolName: system, accessibilityDescription: "PairLatch")
    tray.button?.toolTip = "PairLatch · " + model.heading
  }
  func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows visible: Bool)
    -> Bool
  {
    present()
    return true
  }
}
@main
struct PairLatchApp {
  static func main() {
if CommandLine.arguments.contains("--self-test") {
  let a = Record()
  let b = Record()
  let t = clockNow
  let req = Record(action: "ask", target: b.id)
  let ack = Record(action: "yes", target: req.id, prior: b.id)
  precondition(mode(a, b, t) == .off && mode(req, b, t) == .waiting && mode(b, req, t) == .incoming)
  precondition(mode(req, ack, t) == .on && mode(ack, req, t) == .on)
  precondition(mode(req, Record(), t) == .off && mode(Record(), ack, t) == .off)
  precondition(mode(req, ack, t + 60) == .offline)
  print("PairLatch native consent checks passed")
} else {
  let app = NSApplication.shared
  let delegate = Delegate()
  app.delegate = delegate
  app.setActivationPolicy(.accessory)
  app.run()
}
  }
}
