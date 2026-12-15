// The NOVA app: starts the NOVA program, opens it in your browser, and stops it when
// you quit. All of NOVA itself is the Python program inside the app.
import AppKit
import EventKit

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
        env["NOVA_SUPPORT_CONTACT"] = resources.appendingPathComponent("support_contact.json").path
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

// Calendar access. The permission window has to come from NOVA itself (this program), not from a script,
// so macOS names NOVA in it and lists NOVA under Privacy & Security > Calendars.
// Python runs this as `NOVA --calendar '{json}'`; it prints one JSON line and exits. It only does what
// the request says. NOVA's Python code decides whether that is allowed.
func calendarJSON(_ value: [String: Any]) -> String {
    guard let data = try? JSONSerialization.data(withJSONObject: value), let text = String(data: data, encoding: .utf8)
    else { return "{\"error\":\"failed\"}" }
    return text
}

func calendarAllowed(_ store: EKEventStore) -> Bool {
    var status = EKEventStore.authorizationStatus(for: .event)
    if status == .notDetermined {
        NSApplication.shared.setActivationPolicy(.accessory)  // no Dock icon, but may show macOS's window
        NSApplication.shared.activate(ignoringOtherApps: true)
        var answered = false
        store.requestFullAccessToEvents { _, _ in answered = true }
        let end = Date().addingTimeInterval(90)
        while !answered && Date() < end { RunLoop.current.run(mode: .default, before: Date().addingTimeInterval(0.1)) }
        status = EKEventStore.authorizationStatus(for: .event)
    }
    return status == .fullAccess
}

func calendarEvents(_ store: EKEventStore, _ from: Double, _ to: Double) -> [EKEvent] {
    let predicate = store.predicateForEvents(withStart: Date(timeIntervalSince1970: from),
                                             end: Date(timeIntervalSince1970: to), calendars: nil)
    return store.events(matching: predicate)
}

func runCalendar(_ requestText: String) -> String {
    guard let data = requestText.data(using: .utf8),
          let request = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
          let action = request["action"] as? String else { return calendarJSON(["error": "failed"]) }
    if action == "selftest" {  // touches no calendar data and asks for nothing
        return calendarJSON(["status": EKEventStore.authorizationStatus(for: .event).rawValue])
    }
    let store = EKEventStore()
    if !calendarAllowed(store) { return calendarJSON(["error": "permission"]) }
    if action == "access" { return calendarJSON(["ok": true]) }
    let number = { (key: String) -> Double in (request[key] as? NSNumber)?.doubleValue ?? 0 }
    if action == "list" {
        let events = calendarEvents(store, number("from"), number("to")).prefix(500).map { e -> [String: Any] in
            ["id": e.eventIdentifier ?? "", "title": e.title ?? "",
             "start": e.startDate.timeIntervalSince1970, "end": e.endDate.timeIntervalSince1970,
             "all_day": e.isAllDay, "location": e.location ?? "", "notes": String((e.notes ?? "").prefix(2000)),
             "calendar": e.calendar.title, "editable": e.calendar.allowsContentModifications,
             "guests": e.hasAttendees, "repeats": e.hasRecurrenceRules]
        }
        return calendarJSON(["events": Array(events)])
    }
    var event: EKEvent
    if action == "create" {
        event = EKEvent(eventStore: store)
        event.calendar = store.defaultCalendarForNewEvents
    } else {
        // A repeating event shares one id, so match the start time too.
        let original = number("original_start")
        guard let found = calendarEvents(store, original - 60, original + 86400).first(where: {
            $0.eventIdentifier == (request["id"] as? String) && abs($0.startDate.timeIntervalSince1970 - original) < 60
        }) else { return calendarJSON(["error": "missing"]) }
        event = found
    }
    do {
        if action == "cancel" {
            try store.remove(event, span: .thisEvent)  // this occurrence only
        } else {
            event.title = request["title"] as? String ?? ""
            event.startDate = Date(timeIntervalSince1970: number("start"))
            event.endDate = Date(timeIntervalSince1970: number("end"))
            event.location = request["location"] as? String ?? ""
            event.notes = request["notes"] as? String ?? ""
            try store.save(event, span: .thisEvent)
        }
    } catch { return calendarJSON(["error": "refused"]) }
    return calendarJSON(["ok": true])
}

if CommandLine.arguments.count == 3 && CommandLine.arguments[1] == "--calendar" {
    print(runCalendar(CommandLine.arguments[2]))
    exit(0)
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
