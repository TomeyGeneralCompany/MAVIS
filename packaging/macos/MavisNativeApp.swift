import AppKit
import Foundation
import WebKit

final class MavisAppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate {
    private var window: NSWindow!
    private var webView: WKWebView!
    private var statusItem: NSStatusItem!
    private var backendProcess: Process?
    private var stdoutPipe: Pipe?
    private var stdoutBuffer = ""
    private var studioURL: URL?

    private var launcherPath: String {
        let bundleDir = Bundle.main.bundlePath
        let executable = (bundleDir as NSString).appendingPathComponent("Contents/MacOS/MAVIS")
        if FileManager.default.isExecutableFile(atPath: executable) {
            return executable
        }
        return (CommandLine.arguments[0] as NSString).deletingLastPathComponent + "/MAVIS"
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        buildMainMenu()
        buildStatusBarItem()
        buildMainWindow()
        startBackendAndLoad()
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag {
            window.makeKeyAndOrderFront(nil)
        }
        NSApp.activate(ignoringOtherApps: true)
        return true
    }

    func applicationWillTerminate(_ notification: Notification) {
        stopBackend()
    }

    // Keep MAVIS running in the menu bar when the user closes the window; Cmd+Q quits cleanly.
    func windowShouldClose(_ sender: NSWindow) -> Bool {
        window.orderOut(nil)
        return false
    }

    private func buildMainWindow() {
        let screenFrame = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1280, height: 860)
        let width = min(1240.0, screenFrame.width * 0.9)
        let height = min(840.0, screenFrame.height * 0.9)
        let frame = NSRect(
            x: screenFrame.midX - width / 2.0,
            y: screenFrame.midY - height / 2.0,
            width: width,
            height: height
        )

        window = NSWindow(
            contentRect: frame,
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = "MAVIS Control Room"
        window.minSize = NSSize(width: 880, height: 600)
        window.delegate = self
        window.backgroundColor = NSColor(calibratedRed: 0.788, green: 0.031, blue: 0.137, alpha: 1.0)

        let config = WKWebViewConfiguration()
        config.websiteDataStore = .default()
        webView = WKWebView(frame: window.contentView!.bounds, configuration: config)
        webView.autoresizingMask = [.width, .height]
        webView.navigationDelegate = self
        webView.loadHTMLString(loadingHTML("Starting local MAVIS studio…"), baseURL: nil)

        window.contentView?.addSubview(webView)
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    private func buildStatusBarItem() {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        statusItem.button?.title = "MAVIS"
        let menu = NSMenu()
        menu.addItem(NSMenuItem(title: "Show MAVIS Studio", action: #selector(showWindow), keyEquivalent: ""))
        menu.addItem(NSMenuItem(title: "Open in Default Browser", action: #selector(openInBrowser), keyEquivalent: ""))
        menu.addItem(NSMenuItem.separator())
        menu.addItem(NSMenuItem(title: "Run Scheduled Tick Now", action: #selector(runTickNow), keyEquivalent: ""))
        menu.addItem(NSMenuItem(title: "Enable 5-Minute Background Schedule", action: #selector(installSchedule), keyEquivalent: ""))
        menu.addItem(NSMenuItem(title: "Disable Background Schedule", action: #selector(uninstallSchedule), keyEquivalent: ""))
        menu.addItem(NSMenuItem.separator())
        menu.addItem(NSMenuItem(title: "Run AI Runtime Setup (Terminal)", action: #selector(runSetupInTerminal), keyEquivalent: ""))
        menu.addItem(NSMenuItem(title: "Open MAVIS Data Folder", action: #selector(openDataFolder), keyEquivalent: ""))
        menu.addItem(NSMenuItem.separator())
        menu.addItem(NSMenuItem(title: "Quit MAVIS", action: #selector(quitApp), keyEquivalent: "q"))
        for item in menu.items {
            item.target = self
        }
        statusItem.menu = menu
    }

    private func buildMainMenu() {
        let mainMenu = NSMenu()

        // App menu
        let appItem = NSMenuItem()
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "About MAVIS", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(withTitle: "Hide MAVIS", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        appMenu.addItem(withTitle: "Quit MAVIS", action: #selector(quitApp), keyEquivalent: "q").target = self
        appItem.submenu = appMenu
        mainMenu.addItem(appItem)

        // Edit menu (essential so Cmd+C / Cmd+V / Cmd+A work in WKWebView license & form fields)
        let editItem = NSMenuItem()
        let editMenu = NSMenu(title: "Edit")
        editMenu.addItem(withTitle: "Undo", action: Selector(("undo:")), keyEquivalent: "z")
        editMenu.addItem(withTitle: "Redo", action: Selector(("redo:")), keyEquivalent: "Z")
        editMenu.addItem(NSMenuItem.separator())
        editMenu.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = editMenu
        mainMenu.addItem(editItem)

        // Studio menu
        let studioItem = NSMenuItem()
        let studioMenu = NSMenu(title: "Studio")
        let reloadItem = NSMenuItem(title: "Reload Studio", action: #selector(reloadStudio), keyEquivalent: "r")
        reloadItem.target = self
        studioMenu.addItem(reloadItem)
        let browserItem = NSMenuItem(title: "Open in Default Browser", action: #selector(openInBrowser), keyEquivalent: "b")
        browserItem.target = self
        studioMenu.addItem(browserItem)
        studioMenu.addItem(NSMenuItem.separator())
        let setupItem = NSMenuItem(title: "Run AI Runtime Setup", action: #selector(runSetupInTerminal), keyEquivalent: "")
        setupItem.target = self
        studioMenu.addItem(setupItem)
        let folderItem = NSMenuItem(title: "Open Data Folder", action: #selector(openDataFolder), keyEquivalent: "")
        folderItem.target = self
        studioMenu.addItem(folderItem)
        studioItem.submenu = studioMenu
        mainMenu.addItem(studioItem)

        NSApp.mainMenu = mainMenu
    }

    private func startBackendAndLoad() {
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: launcherPath)
        proc.arguments = ["--headless"]

        let pipe = Pipe()
        proc.standardOutput = pipe
        proc.standardError = FileHandle.standardError
        stdoutPipe = pipe

        pipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            guard !data.isEmpty, let chunk = String(data: data, encoding: .utf8) else { return }
            DispatchQueue.main.async {
                self?.handleStdoutChunk(chunk)
            }
        }

        proc.terminationHandler = { [weak self] p in
            DispatchQueue.main.async {
                guard let self = self else { return }
                if self.studioURL == nil && p.terminationStatus != 0 {
                    self.webView.loadHTMLString(
                        self.loadingHTML("MAVIS backend exited (status \(p.terminationStatus)). Check ~/Library/Application Support/MAVIS/data/macos-error.log"),
                        baseURL: nil
                    )
                }
            }
        }

        do {
            try proc.run()
            backendProcess = proc
        } catch {
            webView.loadHTMLString(loadingHTML("Could not start MAVIS backend: \(error.localizedDescription)"), baseURL: nil)
        }
    }

    private func handleStdoutChunk(_ chunk: String) {
        stdoutBuffer += chunk
        while let range = stdoutBuffer.range(of: "\n") {
            let line = String(stdoutBuffer[..<range.lowerBound]).trimmingCharacters(in: .whitespacesAndNewlines)
            stdoutBuffer = String(stdoutBuffer[range.upperBound...])
            if studioURL == nil && line.hasPrefix("http://127.0.0.1:"), let url = URL(string: line) {
                studioURL = url
                webView.load(URLRequest(url: url))
            }
        }
    }

    private func stopBackend() {
        stdoutPipe?.fileHandleForReading.readabilityHandler = nil
        if let proc = backendProcess, proc.isRunning {
            proc.terminate()
            DispatchQueue.global().asyncAfter(deadline: .now() + 1.5) {
                if proc.isRunning {
                    kill(proc.processIdentifier, SIGKILL)
                }
            }
        }
        backendProcess = nil
    }

    // Allow loopback inside WKWebView; hand off Google OAuth / YouTube / external links to macOS browser.
    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationAction: WKNavigationAction,
        decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
    ) {
        guard let url = navigationAction.request.url else {
            decisionHandler(.allow)
            return
        }
        if url.scheme == "about" {
            decisionHandler(.allow)
            return
        }
        if let host = url.host, host == "127.0.0.1" || host == "localhost" {
            decisionHandler(.allow)
            return
        }
        NSWorkspace.shared.open(url)
        decisionHandler(.cancel)
    }

    private func runHelperCommand(_ args: [String], title: String) {
        DispatchQueue.global(qos: .userInitiated).async {
            let proc = Process()
            proc.executableURL = URL(fileURLWithPath: self.launcherPath)
            proc.arguments = args
            let outPipe = Pipe()
            proc.standardOutput = outPipe
            proc.standardError = outPipe
            do {
                try proc.run()
                proc.waitUntilExit()
                let msg = String(data: outPipe.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
                DispatchQueue.main.async {
                    let alert = NSAlert()
                    alert.messageText = title
                    alert.informativeText = msg.isEmpty
                        ? (proc.terminationStatus == 0 ? "Completed successfully." : "Exited with status \(proc.terminationStatus).")
                        : msg
                    alert.runModal()
                }
            } catch {
                DispatchQueue.main.async {
                    let alert = NSAlert()
                    alert.messageText = title
                    alert.informativeText = error.localizedDescription
                    alert.runModal()
                }
            }
        }
    }

    @objc private func showWindow() {
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    @objc private func reloadStudio() {
        if let url = studioURL {
            webView.load(URLRequest(url: url))
        } else {
            webView.reload()
        }
    }

    @objc private func openInBrowser() {
        if let url = studioURL {
            NSWorkspace.shared.open(url)
        }
    }

    @objc private func runTickNow() {
        runHelperCommand(["--tick"], title: "MAVIS Scheduled Tick")
    }

    @objc private func installSchedule() {
        runHelperCommand(["--install-schedule"], title: "MAVIS Background Schedule")
    }

    @objc private func uninstallSchedule() {
        runHelperCommand(["--uninstall-schedule"], title: "MAVIS Background Schedule")
    }

    @objc private func runSetupInTerminal() {
        let escaped = launcherPath.replacingOccurrences(of: "'", with: "'\\''")
        let script = "tell application \"Terminal\"\nactivate\ndo script \"'\(escaped)' --setup\"\nend tell"
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
        proc.arguments = ["-e", script]
        try? proc.run()
    }

    @objc private func openDataFolder() {
        let dir = (NSHomeDirectory() as NSString).appendingPathComponent("Library/Application Support/MAVIS/data")
        try? FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        NSWorkspace.shared.open(URL(fileURLWithPath: dir))
    }

    @objc private func quitApp() {
        stopBackend()
        NSApp.terminate(nil)
    }

    private func loadingHTML(_ status: String) -> String {
        let safe = status
            .replacingOccurrences(of: "&", with: "&amp;")
            .replacingOccurrences(of: "<", with: "&lt;")
            .replacingOccurrences(of: ">", with: "&gt;")
        return """
        <!doctype html>
        <html><head><meta charset="utf-8"><style>
        body{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;
        background:#c90823;color:#fff;font:17px -apple-system,system-ui,sans-serif;text-align:center;}
        .card{background:#01cac4;padding:28px 36px;border-radius:12px;max-width:480px;box-shadow:0 12px 32px rgba(0,0,0,.25);}
        h1{margin:0 0 10px;font-size:22px;letter-spacing:.04em;}p{margin:0;line-height:1.45;}
        </style></head><body><div class="card"><h1>MAVIS Control Room</h1><p>\(safe)</p></div></body></html>
        """
    }
}

let app = NSApplication.shared
let delegate = MavisAppDelegate()
app.delegate = delegate
app.run()
