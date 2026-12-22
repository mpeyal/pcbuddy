import Foundation

/// An app, plain folder, web link or mail draft.
///
/// Pure: the file system is injected, so tests need no real apps. Paths
/// resolve only to existing plain folders (never a file, a package or a
/// program); names resolve to a well-known home folder ("downloads",
/// "desktop") or to `<name>.app` in the usual application folders,
/// case-insensitively. The client opens folders in Finder and apps with
/// NSWorkspace; nothing here launches anything.
public enum OpenTarget: Equatable, Sendable {
    case folder(path: String)
    case app(path: String)
    case link(url: URL, browser: URL?)
    /// A picture, document, sound or video in the user's home folder (personal build).
    case file(path: String)
    /// All pictures of a folder, shown one after another in Preview (personal build).
    case slideshow(pictures: [String])

    /// Kinds that only show something. Never a program, script, installer,
    /// disk image, web page or macro document: opening one of those runs it.
    public static let pictures: Set<String> = ["png", "jpg", "jpeg", "heic", "heif", "tif", "tiff", "gif", "bmp", "webp"]
    public static let documents: Set<String> = ["pdf", "txt", "csv", "rtf", "docx", "xlsx", "pptx", "mp3", "m4a", "wav", "mp4", "mov"]
    static let fileFolders = ["Downloads", "Desktop", "Pictures", "Documents"]

    static func showable(_ name: String) -> Bool {
        let ext = (name as NSString).pathExtension.lowercased()
        return !name.hasPrefix(".") && (pictures.contains(ext) || documents.contains(ext))
    }

    /// `~/Downloads/cat.jpg`, or `~/Downloads/cat`: the newest file there whose
    /// name has all those words. `cat.jpg` alone: the usual folders in order.
    /// - Parameter files: the plain files of a folder with their dates.
    public static func resolveFile(_ name: String, home: String, files: (String) -> [(name: String, changed: Date)]) -> OpenTarget? {
        let n = name.trimmingCharacters(in: .whitespaces)
        guard !n.isEmpty, !n.contains("\0") else { return nil }
        if !n.contains("/") {
            guard showable(n) else { return nil }
            for folder in fileFolders {
                let dir = home + "/" + folder
                if let hit = files(dir).first(where: { $0.name.lowercased() == n.lowercased() }) { return .file(path: dir + "/" + hit.name) }
            }
            return nil
        }
        guard n.hasPrefix("/") || n.hasPrefix("~/") else { return nil }
        let path = ((n.hasPrefix("~") ? home + n.dropFirst() : n) as NSString).standardizingPath
        let dir = (path as NSString).deletingLastPathComponent, last = (path as NSString).lastPathComponent
        guard dir == home || dir.hasPrefix(home + "/"), !dir.dropFirst(home.count).contains("/."),
              !dir.dropFirst(home.count).hasPrefix("/Library") else { return nil }
        let all = files(dir).filter { showable($0.name) }
        if let hit = all.first(where: { $0.name.lowercased() == last.lowercased() }) { return .file(path: dir + "/" + hit.name) }
        let words = { (s: String) in s.lowercased().split { !$0.isLetter && !$0.isNumber }.map(String.init) }
        let want = words(last)
        guard !want.isEmpty else { return nil }
        return all.filter { f in let have = words(f.name).joined(separator: " "); return want.allSatisfy { have.contains($0) } }
            .max { $0.changed < $1.changed }.map { .file(path: dir + "/" + $0.name) }
    }

    // MARK: names that are only close, and slideshows (personal build)

    static func plain(_ s: String) -> [Character] {
        var n = s.lowercased()
        if n.hasSuffix(".app") { n.removeLast(4) }
        return n.filter { $0.isLetter || $0.isNumber }
    }

    /// How many letters differ (two swapped letters count once), or nil when
    /// the names are too different: one letter in four may be wrong, and a
    /// name under four letters must be exact.
    static func difference(_ a: String, _ b: String) -> Int? {
        let x = plain(a), y = plain(b)
        if x == y { return x.isEmpty ? nil : 0 }
        let most = min(x.count, y.count) / 4
        guard most > 0, abs(x.count - y.count) <= most else { return nil }
        var before: [Int] = [], last = Array(0...y.count)
        for i in 1...x.count {
            var now = [i] + [Int](repeating: 0, count: y.count)
            for j in 1...y.count {
                now[j] = min(last[j] + 1, now[j - 1] + 1, last[j - 1] + (x[i - 1] == y[j - 1] ? 0 : 1))
                if i > 1, j > 1, x[i - 1] == y[j - 2], x[i - 2] == y[j - 1] { now[j] = min(now[j], before[j - 2] + 1) }
            }
            before = last
            last = now
        }
        return last[y.count] <= most ? last[y.count] : nil
    }

    /// The user's folders with that name or nearly that name, best first: in
    /// the home folder, then on the desktop and in Documents, Downloads and Pictures.
    /// `first`: stop at the first place that has one, so a folder in the home
    /// folder needs no permission to look at the desktop.
    static func foldersLike(_ name: String, home: String, first: Bool = false, isFolder: (String) -> Bool,
                            list: (String) -> [String]) -> [(path: String, off: Int)] {
        var hits: [(path: String, off: Int)] = []
        for dir in [home] + ["Downloads", "Desktop", "Documents", "Pictures"].map({ home + "/" + $0 }) {
            if first, !hits.isEmpty { break }
            for entry in list(dir).sorted() where !entry.hasPrefix(".") && !(dir == home && entry == "Library") {
                guard let off = difference(name, entry), isFolder(dir + "/" + entry) else { continue }
                hits.append((dir + "/" + entry, off))
            }
        }
        let best = hits.map(\.off).min()
        return hits.filter { $0.off == best }
    }

    /// A folder or app whose name is close to `name`: "picture" opens
    /// Pictures. Nil when differently named ones are equally close.
    public static func closest(_ name: String, home: String, isFolder: (String) -> Bool,
                               list: (String) -> [String]) -> OpenTarget? {
        guard !name.contains("/"), !name.contains("\0") else { return nil }
        var hits: [(OpenTarget, String, Int)] = []
        for dir in appDirectories(home: home) {
            for entry in list(dir).sorted() where entry.lowercased().hasSuffix(".app") {
                if let off = difference(name, entry) { hits.append((.app(path: dir + "/" + entry), dir + "/" + entry, off)) }
            }
        }
        let app = hits.contains { $0.2 == 0 }  // "fire fox": no need to look for folders
        if !app {
            hits = foldersLike(name, home: home, first: true, isFolder: isFolder, list: list).map { (.folder(path: $0.path), $0.path, $0.off) } + hits
        }
        guard let best = hits.map(\.2).min() else { return nil }
        let top = hits.filter { $0.2 == best }
        return Set(top.map { String(plain(($0.1 as NSString).lastPathComponent)) }).count == 1 ? top[0].0 : nil
    }

    /// "slideshow Pictures" -> "Pictures", "slideshow" -> "". Nil: not a slideshow.
    public static func slideshowFolder(_ name: String) -> String? {
        let n = name.trimmingCharacters(in: .whitespaces)
        guard n.lowercased() == "slideshow" || n.lowercased().hasPrefix("slideshow ") else { return nil }
        return n.dropFirst(9).trimmingCharacters(in: .whitespaces)
    }

    /// The folder's pictures. Two folders with the same name: the one with more pictures.
    /// - Parameter pictures: the picture files in a folder and the folders in it, in order.
    public static func slideshow(_ folder: String, home: String, isFolder: (String) -> Bool, list: (String) -> [String],
                                 pictures: (String) -> [String]) -> OpenTarget? {
        var from: [String] = []
        if case .folder(let path)? = resolve(folder, home: home, isFolder: isFolder, list: { _ in [] }) { from.append(path) }
        if !folder.contains("/"), !folder.hasPrefix("~") {
            from += foldersLike(folder, home: home, isFolder: isFolder, list: list).filter { from.isEmpty || $0.off == 0 }.map(\.path)
        }
        guard !from.isEmpty else { return nil }
        let sets = from.map(pictures)
        return .slideshow(pictures: sets.dropFirst().reduce(sets[0]) { $1.count > $0.count ? $1 : $0 })
    }

    public enum LinkError: String, Error {
        case scheme = "open_scheme_refused"
        case invalid = "open_invalid_url"
    }

    /// A refused scheme never falls through to an application lookup.
    public static func linkURL(_ name: String) throws -> URL? {
        let text = name.trimmingCharacters(in: .whitespaces)
        guard text.range(of: #"^[a-zA-Z][a-zA-Z0-9+.-]*:"#, options: .regularExpression) != nil else { return nil }
        let scheme = text.prefix { $0 != ":" }.lowercased()
        guard ["http", "https", "mailto"].contains(scheme) else { throw LinkError.scheme }
        guard text.count <= 200, !text.contains("\\"),
              let decoded = text.removingPercentEncoding,
              decoded.rangeOfCharacter(from: .controlCharacters) == nil,
              let url = URL(string: text, encodingInvalidCharacters: false),
              let parts = URLComponents(url: url, resolvingAgainstBaseURL: false),
              parts.user == nil, parts.password == nil else { throw LinkError.invalid }
        if scheme == "mailto" {
            guard parts.host == nil, parts.fragment == nil,
                  parts.percentEncodedPath.range(of: #"^[^@/:,;?&%]+@[\w.-]+$"#, options: .regularExpression) != nil,
                  (parts.queryItems ?? []).allSatisfy({ ["subject", "body"].contains($0.name.lowercased()) && $0.value != nil })
            else { throw LinkError.invalid }
        } else {
            guard let host = parts.percentEncodedHost, !host.isEmpty, !host.contains("%"),
                  parts.port.map({ (1...65535).contains($0) }) ?? true else { throw LinkError.invalid }
        }
        return url
    }

    /// Spoken folder names -> path under the home folder ("" = home itself),
    /// or an absolute path.
    public static let folders: [String: String] = [
        "home": "", "home folder": "", "desktop": "Desktop", "documents": "Documents", "downloads": "Downloads",
        "pictures": "Pictures", "music": "Music", "movies": "Movies", "public": "Public",
        "applications": "/Applications",
    ]

    public static func appDirectories(home: String) -> [String] {
        ["/Applications", "/Applications/Utilities", "/System/Applications", "/System/Applications/Utilities",
         home + "/Applications"]
    }

    /// - Parameters:
    ///   - isFolder: true when `path` is an existing plain folder (not a package).
    ///   - list: the entry names of a directory.
    public static func resolve(_ name: String, home: String, isFolder: (String) -> Bool,
                               list: (String) -> [String]) -> OpenTarget? {
        let n = name.trimmingCharacters(in: .whitespaces)
        guard !n.isEmpty, !n.contains("\0") else { return nil }
        if n.hasPrefix("/") || n == "~" || n.hasPrefix("~/") {
            let raw = n.hasPrefix("~") ? home + n.dropFirst() : n
            let path = (raw as NSString).standardizingPath
            return isFolder(path) ? .folder(path: path) : nil
        }
        let low = n.lowercased()
        if let sub = folders[low] {
            let path = sub.hasPrefix("/") ? sub : sub.isEmpty ? home : home + "/" + sub
            if isFolder(path) { return .folder(path: path) }
        }
        guard !n.contains("/") else { return nil }
        let want = low.hasSuffix(".app") ? low : low + ".app"
        for dir in appDirectories(home: home) {
            if let hit = list(dir).first(where: { $0.lowercased() == want }) { return .app(path: dir + "/" + hit) }
        }
        return nil
    }
}
