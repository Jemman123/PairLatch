import AppKit
import CryptoKit
import ServiceManagement
import SwiftUI

let unpaired = controls.appendingPathComponent("unpaired")

struct PairingDetails {
  let json: String
  let fingerprint: String

  init(host: String, user: String, publicKey: String) throws {
    let parts = publicKey.split(whereSeparator: \.isWhitespace)
    let prefix = Data([0, 0, 0, 11] + Array("ssh-ed25519".utf8) + [0, 0, 0, 32])
    guard parts.count >= 2, parts[0] == "ssh-ed25519",
      let raw = Data(base64Encoded: String(parts[1])), raw.count == 51, raw.prefix(19) == prefix,
      host.range(of: #"^[A-Za-z0-9][A-Za-z0-9.-]{0,252}$"#, options: .regularExpression) != nil
    else { throw CocoaError(.fileReadCorruptFile) }
    let fields = ["host": host, "user": user, "key": "ssh-ed25519 " + String(parts[1])]
    json = String(decoding: try JSONEncoder().encode(fields), as: UTF8.self)
    fingerprint = "SHA256:" + Data(SHA256.hash(data: raw)).base64EncodedString()
      .replacingOccurrences(of: "=", with: "")
  }
}

struct SetupPanel: View {
  @ObservedObject var model: Exchange
  @Environment(\.dismiss) var dismiss
  @State private var host = ""
  @State private var feedback = ""
  @State private var confirming = false
  @State private var updating = false
  @State private var login = SMAppService.mainApp.status
  @State private var disabled = FileManager.default.fileExists(atPath: unpaired.path)

  var body: some View {
    let publicKey = try? String(contentsOfFile: "/etc/ssh/ssh_host_ed25519_key.pub", encoding: .utf8)
    let details = publicKey.flatMap { try? PairingDetails(host: host, user: NSUserName(), publicKey: $0) }
    VStack(alignment: .leading, spacing: 12) {
      Text("PairLatch setup").font(.title2)
      Text("1. Enable Remote Login for this account in System Settings → General → Sharing. Use a limited account.")
      TextField("Mac .local hostname or LAN IPv4 address", text: $host)
      if let details = details {
        Text(details.fingerprint).font(.system(.body, design: .monospaced)).textSelection(.enabled)
        Text("2. Compare this fingerprint on the PC. Copy the pairing details into PC Setup.")
        Button("Copy pairing details") {
          NSPasteboard.general.clearContents()
          NSPasteboard.general.setString(details.json, forType: .string)
          feedback = "Copied pairing details."
        }
      } else {
        Text("Enter the address shown under Remote Login. PairLatch also needs the Mac’s public SSH host key.")
      }
      Text("3. Install the PC’s public key using the exchange-only SFTP setup. Then check the connection on the PC.")
      let release = Bundle.main.object(forInfoDictionaryKey: "PairLatchRelease") as? String ?? "main"
      Link("Exchange-only SFTP setup", destination: URL(string: "https://github.com/Jemman123/PairLatch/blob/\(release)/SETUP.md#exchange-only-sftp-on-macos")!)
      Divider()
      Text(model.current == .offline ? "No current PC heartbeat." : "The PC and Mac are exchanging consent records.")
      Button(login == .enabled ? "Stop opening at sign-in" : "Open PairLatch at sign-in") {
        do {
          if login == .enabled { try SMAppService.mainApp.unregister() }
          else { try SMAppService.mainApp.register() }
          login = SMAppService.mainApp.status
          feedback = login == .requiresApproval ? "Approve PairLatch in System Settings → Login Items." : "Login setting updated."
        } catch { feedback = "Could not change sign-in. Check System Settings → Login Items." }
      }
      if disabled {
        Button("Allow pairing again") {
          do {
            try FileManager.default.removeItem(at: unpaired)
            disabled = false
            model.refresh()
            feedback = "Ready for a new request."
          } catch { feedback = "Could not enable pairing. Check the exchange folder." }
        }
      } else {
        Button("Unpair this Mac") { confirming = true }
          .confirmationDialog("Stop transfers and disable pairing on this Mac?", isPresented: $confirming) {
            Button("Unpair", role: .destructive) {
              do {
                try model.unpair()
                disabled = true
                feedback = "Unpaired. Remove this PC’s authorized key line to revoke SFTP access."
              } catch { feedback = "Could not unpair. Check the exchange folder." }
            }
          }
      }
      if !feedback.isEmpty { Text(feedback) }
      Button("Install available update") { checkForUpdate(release) }.disabled(updating)
      Button("Done") { dismiss() }.keyboardShortcut(.defaultAction)
    }.padding(24).frame(width: 520)
  }

  @MainActor
  func checkForUpdate(_ release: String) {
    let runtimes = [
      FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(
        "Library/Application Support/PairLatch/ssh-runtime/bin/python").path,
      "/opt/homebrew/bin/python3", "/usr/local/bin/python3",
    ]
    guard let python = runtimes.first(where: { FileManager.default.isExecutableFile(atPath: $0) }),
      let helper = Bundle.main.url(forResource: "update", withExtension: "py")
    else {
      feedback = "Install Python 3.13 or later to use automatic updates on this Mac."
      return
    }
    let app = Bundle.main.bundleURL.path
    let pid = String(ProcessInfo.processInfo.processIdentifier)
    updating = true
    feedback = "Checking for updates…"
    let process = Process()
    let output = Pipe()
    process.executableURL = URL(fileURLWithPath: python)
    process.arguments = ["-I", helper.path, release, "--apply-mac", app, "--pid", pid]
    process.standardOutput = output
    process.standardError = output
    process.terminationHandler = { _ in
      let result = String(decoding: output.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
      DispatchQueue.main.async {
        updating = false
        feedback = result.trimmingCharacters(in: .whitespacesAndNewlines)
      }
    }
    do {
      try process.run()
    } catch {
      updating = false
      feedback = "The updater could not start."
    }
  }
}
