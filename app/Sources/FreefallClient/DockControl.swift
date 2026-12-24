import AppKit
import FreefallCore

/// Apps kept in the Dock (personal build): through the Dock's own settings, which it reads when
/// it starts, so it is started anew and the result read back. Returns an error or nil.
enum DockControl {
    private static let domain = "com.apple.dock" as CFString, key = "persistent-apps" as CFString

    static func tiles() -> [[String: Any]]? {
        CFPreferencesAppSynchronize(domain)
        return CFPreferencesCopyAppValue(key, domain) as? [[String: Any]]
    }

    static func add(_ path: String) -> String? {
        let app = URL(fileURLWithPath: path, isDirectory: true)
        guard let now = tiles() else { return "dock_failed" }
        if DockTiles.has(app, in: now) { return nil }
        let label = FileManager.default.displayName(atPath: path)
        let next = DockTiles.adding(app, label: label.hasSuffix(".app") ? String(label.dropLast(4)) : label, id: Bundle(url: app)?.bundleIdentifier, to: now)
        return save(next) { DockTiles.has(app, in: $0) }
    }

    static func remove(_ name: String) -> String? {
        guard let now = tiles() else { return "dock_failed" }
        guard let next = DockTiles.removing(name, from: now) else { return "not_in_dock" }
        return save(next) { $0.count == next.count }
    }

    private static func save(_ next: [[String: Any]], _ done: ([[String: Any]]) -> Bool) -> String? {
        CFPreferencesSetAppValue(key, next as CFArray, domain)
        guard CFPreferencesAppSynchronize(domain) else { return "dock_failed" }
        func dock() -> pid_t? { NSRunningApplication.runningApplications(withBundleIdentifier: "com.apple.dock").first { !$0.isTerminated }?.processIdentifier }
        guard let old = dock() else { return "dock_failed" }
        kill(old, SIGTERM)  // macOS starts it again at once
        for _ in 0..<60 {
            usleep(100_000)
            if let new = dock(), new != old, let now = tiles() { return done(now) ? nil : "dock_failed" }
        }
        return "dock_failed"
    }
}
