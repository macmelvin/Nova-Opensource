// The NOVA app: starts the NOVA program, opens it in your browser, and stops it when
// you quit. All of NOVA itself is the Python program inside the app.
import AppKit

let restartCode: Int32 = 75

final class App: NSObject, NSApplicationDelegate {
    var process: Process?
    var quitting = false
    let environment = ProcessInfo.processInfo.environment

    var home: URL {
        if let chosen = environment["NOVA_HOME"] { return URL(fileURLWithPath: chosen) }
        return FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("NOVA")
    }
    var port: String { environment["NOVA_PORT"] ?? "8830" }
    var address: URL { URL(string: "http://127.0.0.1:\(port)/")! }
    var log: URL { home.appendingPathComponent("logs/app.log") }

    func applicationDidFinishLaunching(_ notification: Notification) {
        buildMenu()
        guard let python = findPython() else { return askForPython() }
        start(python, open: !CommandLine.arguments.contains("--background")
              && environment["NOVA_OPEN"] != "0")
    }

    // Apple's own /usr/bin/python3 only works once the Command Line Tools are installed,
    // so look for real installations.
    func findPython() -> String? {
        if let chosen = environment["NOVA_PYTHON"] {
            return FileManager.default.isExecutableFile(atPath: chosen) ? chosen : nil
        }
        let places = ["/Library/Developer/CommandLineTools/usr/bin/python3",
                      "/Applications/Xcode.app/Contents/Developer/usr/bin/python3",
                      "/opt/homebrew/bin/python3",
                      "/Library/Frameworks/Python.framework/Versions/Current/bin/python3",
                      "/usr/local/bin/python3"]
        return places.first { FileManager.default.isExecutableFile(atPath: $0) && recentEnough($0) }
    }

    func recentEnough(_ python: String) -> Bool {
        let check = Process()
        check.executableURL = URL(fileURLWithPath: python)
        check.arguments = ["-c", "import sys; sys.exit(sys.version_info < (3, 9))"]
        do { try check.run() } catch { return false }
        check.waitUntilExit()
        return check.terminationStatus == 0
    }

    func askForPython() {
        let alert = NSAlert()
        alert.messageText = "NOVA needs Apple's free developer tools"
        alert.informativeText = "They include Python, which NOVA runs on. Press Install, follow Apple's window, then open NOVA again."
        alert.addButton(withTitle: "Install")
        alert.addButton(withTitle: "Quit")
        NSApp.activate(ignoringOtherApps: true)
        if alert.runModal() == .alertFirstButtonReturn {
            let install = Process()
            install.executableURL = URL(fileURLWithPath: "/usr/bin/xcode-select")
            install.arguments = ["--install"]
            try? install.run()
        }
        NSApp.terminate(nil)
    }

    func start(_ python: String, open: Bool) {
        let resources = Bundle.main.resourceURL!
        let program = resources.appendingPathComponent("app")
        let files = FileManager.default
        try? files.createDirectory(at: log.deletingLastPathComponent(), withIntermediateDirectories: true,
                                   attributes: [.posixPermissions: 0o700])
        try? files.setAttributes([.posixPermissions: 0o700], ofItemAtPath: home.path)
        if !files.fileExists(atPath: log.path) {
            files.createFile(atPath: log.path, contents: nil, attributes: [.posixPermissions: 0o600])
        }

        var env = environment
        env["NOVA_APP"] = "1"
        env["NOVA_HOME"] = home.path
        env["NOVA_APP_PATH"] = Bundle.main.bundlePath
        env["NOVA_OPEN"] = open ? "1" : "0"
        env["PYTHONDONTWRITEBYTECODE"] = "1"  // never write inside the app
        env["PYTHONPATH"] = program.path
        env["NOVA_UPDATE_KEY"] = resources.appendingPathComponent("update_key.json").path
        // The edition is fixed by what is inside the app, not by the surrounding environment.
        let customer = files.fileExists(atPath: resources.appendingPathComponent("customer").path)
        env["NOVA_EDITION"] = customer ? "customer" : nil

        let child = Process()
        child.executableURL = URL(fileURLWithPath: python)
        child.arguments = ["-B", "-m", "nova.boot"]
        child.currentDirectoryURL = program
        child.environment = env
        if let output = try? FileHandle(forWritingTo: log) {
            _ = try? output.seekToEnd()
            child.standardOutput = output
            child.standardError = output
        }
        child.terminationHandler = { finished in
            DispatchQueue.main.async { self.ended(finished.terminationStatus, python) }
        }
        do {
            try child.run()
            process = child
        } catch {
            report("NOVA could not start: \(error.localizedDescription)")
        }
    }

    var lastStart = Date()
    var failures = 0

    func ended(_ status: Int32, _ python: String) {
        if quitting { return }
        if status == restartCode {
            lastStart = Date()
            failures = 0
            return start(python, open: false)
        }
        // One automatic retry: this is how a failed update gets replaced by the old version.
        failures += 1
        if status != 0 && failures == 1 && Date().timeIntervalSince(lastStart) < 90 {
            return start(python, open: true)
        }
        if status == 0 { return NSApp.terminate(nil) }
        let recent = (try? String(contentsOf: log, encoding: .utf8))?
            .split(separator: "\n").suffix(4).joined(separator: "\n") ?? ""
        report("NOVA stopped unexpectedly.\n\n\(recent)\n\nYour data is safe. Try opening NOVA again. If another NOVA is already running, quit it first. Details are in:\n\(log.path)")
    }

    func report(_ text: String) {
        FileHandle.standardError.write((text + "\n").data(using: .utf8)!)
        if environment["NOVA_NO_ALERTS"] != "1" {
            let alert = NSAlert()
            alert.messageText = "NOVA"
            alert.informativeText = text
            NSApp.activate(ignoringOtherApps: true)
            alert.runModal()
        }
        NSApp.terminate(nil)
    }

    func buildMenu() {
        let bar = NSMenu()
        let item = NSMenuItem()
        let menu = NSMenu()
        let open = NSMenuItem(title: "Open NOVA", action: #selector(openNova), keyEquivalent: "o")
        open.target = self
        menu.addItem(open)
        menu.addItem(.separator())
        menu.addItem(NSMenuItem(title: "Quit NOVA", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q"))
        item.submenu = menu
        bar.addItem(item)
        NSApp.mainMenu = bar
    }

    @objc func openNova() { NSWorkspace.shared.open(address) }

    // Clicking the Dock icon opens NOVA again.
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows: Bool) -> Bool {
        openNova()
        return false
    }

    func applicationWillTerminate(_ notification: Notification) {
        quitting = true
        guard let child = process, child.isRunning else { return }
        child.terminate()
        child.waitUntilExit()
    }
}

let application = NSApplication.shared
let delegate = App()
application.delegate = delegate
application.setActivationPolicy(.regular)
// Quit tidily when asked by the system too.
signal(SIGTERM, SIG_IGN)
let stop = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
stop.setEventHandler { NSApp.terminate(nil) }
stop.resume()
application.run()
