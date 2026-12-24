import Foundation

/// Setting up a downloaded app (personal build), the part without side effects: which setup
/// file is meant, and whether it is newer. FreefallClient/AppInstaller.swift does the rest.
public struct SetupFile: Equatable, Sendable {
    /// `volume`: a disk image that is open already.
    public enum Kind: Sendable { case image, package, volume }
    public let path: String, date: Date, kind: Kind

    public init(path: String, date: Date, kind: Kind) { (self.path, self.date, self.kind) = (path, date, kind) }

    static func plain(_ s: String) -> String { String(s.lowercased().filter { $0.isLetter || $0.isNumber }) }
    var name: String { Self.plain(((path as NSString).lastPathComponent as NSString).deletingPathExtension) }

    /// "parrot ready" is ParrotReady-1.6.1-universal.dmg. The newest one, a file before an open
    /// image. Nothing named: the newest file, but never this app's own or the one it came from.
    public static func choose(_ said: String?, from all: [SetupFile]) -> SetupFile? {
        let newest = all.sorted { $0.date > $1.date }
        guard let said else {
            return newest.first { $0.kind != .volume && !$0.name.hasPrefix("freefall") && !$0.name.hasPrefix("buddy") }
        }
        let want = plain(said)
        guard want.count >= 2 else { return nil }
        let fit = newest.filter { $0.name.contains(want) }
        return fit.first { $0.kind != .volume } ?? fit.first
    }

    /// "4.10.2" is newer than "4.8.2".
    public static func newer(_ a: String, than b: String) -> Bool { a.compare(b, options: .numeric) == .orderedDescending }

    /// An app that is itself an installer is not copied, it is run.
    public static func isInstaller(_ app: String) -> Bool {
        app.range(of: #"^(un)?install\b|\b(un)?installer\b|\bsetup\b"#, options: [.regularExpression, .caseInsensitive]) != nil
    }

    /// The download mark with "moved by the user" set, as Finder does when an app is dragged to
    /// Applications. macOS still checks the app and asks at its first start.
    public static func moved(quarantine: String) -> String? {
        let parts = quarantine.split(separator: ";", maxSplits: 1, omittingEmptySubsequences: false)
        guard parts.count == 2, let flags = UInt32(parts[0], radix: 16) else { return nil }
        return String(format: "%04x", flags | 0x0100) + ";" + parts[1]
    }
}

/// The apps kept in the Dock, as its settings hold them.
public enum DockTiles {
    static func url(_ tile: [String: Any]) -> String? {
        ((tile["tile-data"] as? [String: Any])?["file-data"] as? [String: Any])?["_CFURLString"] as? String
    }
    static func plain(_ url: String) -> String { url.hasSuffix("/") ? String(url.dropLast()) : url }

    public static func label(_ tile: [String: Any]) -> String {
        if let s = (tile["tile-data"] as? [String: Any])?["file-label"] as? String, !s.isEmpty { return s }
        return url(tile).flatMap { URL(string: $0)?.deletingPathExtension().lastPathComponent } ?? ""
    }
    public static func has(_ app: URL, in tiles: [[String: Any]]) -> Bool {
        tiles.contains { url($0).map(plain) == plain(app.absoluteString) }
    }
    public static func adding(_ app: URL, label: String, id: String?, to tiles: [[String: Any]]) -> [[String: Any]] {
        var data: [String: Any] = ["file-data": ["_CFURLString": app.absoluteString, "_CFURLStringType": 15], "file-label": label, "file-type": 41]
        if let id { data["bundle-identifier"] = id }
        return tiles + [["tile-type": "file-tile", "tile-data": data]]
    }
    /// Nil: no app of that name is kept in the Dock.
    public static func removing(_ said: String, from tiles: [[String: Any]]) -> [[String: Any]]? {
        guard let i = SystemAction.openApp(said, in: tiles.map(label)) else { return nil }
        var rest = tiles
        rest.remove(at: i)
        return rest
    }
}

/// A disk image that is open, from `hdiutil info -plist`.
public struct OpenImage: Equatable {
    public let mount: String
    public let writable: Bool

    /// Only what Finder shows (in /Volumes): macOS keeps images of its own elsewhere.
    public static func list(_ plist: Data) -> [OpenImage] {
        let root = (try? PropertyListSerialization.propertyList(from: plist, format: nil)) as? [String: Any]
        return ((root?["images"] as? [[String: Any]]) ?? []).flatMap { image -> [OpenImage] in
            let writable = image["writeable"] as? Bool ?? true
            return ((image["system-entities"] as? [[String: Any]]) ?? []).compactMap { $0["mount-point"] as? String }
                .filter { $0.hasPrefix("/Volumes/") }.map { OpenImage(mount: $0, writable: writable) }
        }
    }
}
