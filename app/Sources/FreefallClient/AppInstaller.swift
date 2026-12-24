import AppKit
import FreefallCore

/// "Install ParrotReady" (personal build): from a setup file in Downloads or on the desktop to
/// Applications, as dragging it there. Only an app that Apple's own check accepts is copied;
/// that check is never worked around. An older version goes to the Trash. Returns an error or nil.
struct AppInstaller {
    var folders = ["~/Downloads", "~/Desktop"].map { URL(fileURLWithPath: ($0 as NSString).expandingTildeInPath, isDirectory: true) }
    var volumes: URL? = URL(fileURLWithPath: "/Volumes", isDirectory: true)
    var applications = URL(fileURLWithPath: "/Applications", isDirectory: true)
    var mounter: UpdateInstall.DiskImageMounting = UpdateInstall.Hdiutil()
    /// Gatekeeper: notarized, or from the App Store. `kind`: execute (an app), install (a package).
    var accepted: (URL, String) -> Bool = { url, kind in tool("/usr/sbin/spctl", ["--assess", "--type", kind, url.path]) }
    var show: (URL) -> Void = { NSWorkspace.shared.open($0) }
    var start: (URL) -> Void = { url in
        let cfg = NSWorkspace.OpenConfiguration()
        cfg.activates = true
        NSWorkspace.shared.openApplication(at: url, configuration: cfg) { _, _ in }  // macOS may ask the user first
    }
    var running: (URL) -> Bool = { url in
        NSWorkspace.shared.runningApplications.contains { $0.bundleURL?.standardizedFileURL.path == url.standardizedFileURL.path }
    }
    private let fm = FileManager.default

    func run(_ name: String?) -> String? {
        guard let file = SetupFile.choose(name, from: found()) else { return "no_setup" }
        let url = URL(fileURLWithPath: file.path)
        switch file.kind {
        case .package: return package(url)
        case .volume: return install(from: url, image: nil, name: name)
        case .image:
            let place = fm.temporaryDirectory.appendingPathComponent("buddy-setup-\(UUID().uuidString)", isDirectory: true)
            guard (try? fm.createDirectory(at: place, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])) != nil else { return "setup_failed" }
            defer { try? fm.removeItem(at: place) }  // an empty folder again
            let device: String?
            do { device = try mounter.attach(url, at: place) } catch {
                show(url)  // it has a licence to read, a password, or it is damaged: Finder says which
                return "setup_by_hand"
            }
            defer { mounter.detach(place, device: device) }
            return install(from: place, image: url, name: name)
        }
    }

    func found() -> [SetupFile] {
        func date(_ u: URL) -> Date { (try? u.resourceValues(forKeys: [.contentModificationDateKey]))?.contentModificationDate ?? .distantPast }
        func list(_ u: URL) -> [URL] { (try? fm.contentsOfDirectory(at: u, includingPropertiesForKeys: [.contentModificationDateKey], options: .skipsHiddenFiles)) ?? [] }
        let files = folders.flatMap(list).compactMap { u -> SetupFile? in
            guard let kind = ["dmg": SetupFile.Kind.image, "pkg": .package, "mpkg": .package][u.pathExtension.lowercased()] else { return nil }
            return SetupFile(path: u.path, date: date(u), kind: kind)
        }
        let open = (volumes.map(list) ?? []).filter { v in
            guard !isLink(v), (try? v.resourceValues(forKeys: [.volumeIsReadOnlyKey]))?.volumeIsReadOnly == true || isLink(v.appendingPathComponent("Applications")) else { return false }
            let (apps, packages) = contents(v)
            return !apps.isEmpty || !packages.isEmpty
        }
        return files + open.map { SetupFile(path: $0.path, date: date($0), kind: .volume) }
    }

    private func isLink(_ u: URL) -> Bool { (try? fm.destinationOfSymbolicLink(atPath: u.path)) != nil }
    private func contents(_ dir: URL) -> (apps: [URL], packages: [URL]) {
        let all = ((try? fm.contentsOfDirectory(at: dir, includingPropertiesForKeys: nil, options: .skipsHiddenFiles)) ?? []).filter { !isLink($0) }
        return (all.filter { $0.pathExtension.lowercased() == "app" }, all.filter { ["pkg", "mpkg"].contains($0.pathExtension.lowercased()) })
    }
    private func label(_ u: URL) -> String { u.deletingPathExtension().lastPathComponent }

    private func install(from dir: URL, image: URL?, name: String?) -> String? {
        let (apps, packages) = contents(dir)
        if apps.isEmpty, packages.count == 1 {
            // Apple's Installer reads it after the image is closed again.
            let copy = fm.temporaryDirectory.appendingPathComponent("buddy-setup-\(UUID().uuidString)", isDirectory: true)
            let file = copy.appendingPathComponent(packages[0].lastPathComponent)
            guard accepted(packages[0], "install") else { return "setup_untrusted" }
            do {
                try fm.createDirectory(at: copy, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
                try fm.copyItem(at: packages[0], to: file)
            } catch { return "setup_failed" }
            return package(file)
        }
        let chosen = apps.count == 1 ? apps[0] : name.flatMap { SystemAction.openApp($0, in: apps.map(label)) }.map { apps[$0] }
        guard let app = chosen, !SetupFile.isInstaller(label(app)) else {
            show(image ?? dir)
            return "setup_by_hand"
        }
        return copy(app, image: image)
    }

    private func package(_ url: URL) -> String? {
        guard accepted(url, "install") else { return "setup_untrusted" }
        show(url)
        return "setup_installer"
    }

    private func info(_ app: URL) -> (id: String?, version: String) {
        let d = NSDictionary(contentsOf: app.appendingPathComponent("Contents/Info.plist"))
        return (d?["CFBundleIdentifier"] as? String, d?["CFBundleShortVersionString"] as? String ?? d?["CFBundleVersion"] as? String ?? "0")
    }

    private func copy(_ app: URL, image: URL?) -> String? {
        let new = info(app), target = applications.appendingPathComponent(app.lastPathComponent, isDirectory: true)
        guard let id = new.id, !id.hasPrefix("ai.freefall") else { return "setup_other" }  // never this app over itself
        let there = fm.fileExists(atPath: target.path)
        if there {
            let old = info(target)
            guard old.id == id else { return "setup_other" }
            guard SetupFile.newer(new.version, than: old.version) else { return "setup_same" }
            if running(target) { return "setup_running" }
        }
        guard accepted(app, "execute") else { return "setup_untrusted" }
        let check = UpdateInstall.SecSignatureChecker(), team = check.signature(of: app, team: nil).teamID
        if there, team == nil || check.signature(of: target, team: nil).teamID != team { return "setup_other" }  // another maker's
        let staged = applications.appendingPathComponent(".\(label(app)).buddy-setup.app", isDirectory: true)
        try? fm.removeItem(at: staged)  // ours, from a run that was cut off
        guard Self.tool("/usr/bin/ditto", [app.path, staged.path]), check.signature(of: staged, team: nil).valid else {
            try? fm.removeItem(at: staged)
            return "setup_failed"
        }
        mark(staged, from: image)
        var trashed: NSURL?
        if there {
            do { try fm.trashItem(at: target, resultingItemURL: &trashed) } catch {
                try? fm.removeItem(at: staged)
                return "setup_blocked"
            }
        }
        do { try fm.moveItem(at: staged, to: target) } catch {
            try? fm.removeItem(at: staged)
            if let trashed { try? fm.moveItem(at: trashed as URL, to: target) }
            return "setup_failed"
        }
        start(target)
        return nil
    }

    /// The mark of a downloaded file: with it macOS makes its own check at the first start.
    private func mark(_ app: URL, from image: URL?) {
        let key = "com.apple.quarantine"
        func read(_ u: URL) -> String? {
            var b = [UInt8](repeating: 0, count: 1024)
            let n = getxattr(u.path, key, &b, b.count, 0, 0)
            return n > 0 ? String(decoding: b[0..<n], as: UTF8.self) : nil
        }
        guard let mark = (read(app) ?? image.flatMap(read)).flatMap(SetupFile.moved) else { return }
        let bytes = Array(mark.utf8)
        setxattr(app.path, key, bytes, bytes.count, 0, 0)
    }

    static func tool(_ path: String, _ args: [String]) -> Bool {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: path)
        p.arguments = args
        p.standardInput = FileHandle.nullDevice
        p.standardOutput = FileHandle.nullDevice
        p.standardError = FileHandle.nullDevice
        do { try p.run() } catch { return false }
        p.waitUntilExit()
        return p.terminationStatus == 0
    }
}
