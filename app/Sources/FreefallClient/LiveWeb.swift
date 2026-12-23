import AppKit
import ApplicationServices
import FreefallCore
import ScreenCaptureKit

/// A solid block of one colour, in pixels of the window's picture.
struct ColorBlock: Equatable {
    var x0: Int, y0: Int, x1: Int, y1: Int
    var width: Int { x1 - x0 + 1 }
    var height: Int { y1 - y0 + 1 }
    var area: Int { width * height }

    /// At the same place. The text cursor may cover its left edge, and the frame of a chosen box its top and its end.
    func isAt(_ o: ColorBlock) -> Bool {
        let edge = max(4, max(height, o.height) * 2 / 5)
        return abs(x1 - o.x1) < 4 && (abs(y1 - o.y1) < edge || abs(y0 - o.y0) < edge)
    }

    /// The largest block of every colour (0xRRGGBB): the slides in the side bar have small ones.
    static func find(_ p: Pixels, _ colors: [Int], top: Int = 0) -> [ColorBlock?] {
        guard !colors.isEmpty else { return [] }
        let parts = colors.map { (r: $0 >> 16 & 255, g: $0 >> 8 & 255, b: $0 & 255) }
        // Which rough colours can be one of these: most of a page is ruled out here.
        func cell(_ r: Int, _ g: Int, _ b: Int) -> Int { (r >> 3) * 1024 + (g >> 3) * 32 + (b >> 3) }
        var rough = [Bool](repeating: false, count: 1 << 15)
        for c in parts {
            for r in [c.r - 2, c.r + 2] { for g in [c.g - 2, c.g + 2] { for b in [c.b - 2, c.b + 2] {
                rough[cell(max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b)))] = true
            } } }
        }
        var open = [[ColorBlock]](repeating: [], count: colors.count)
        rough.withUnsafeBufferPointer { rough in
            for y in stride(from: max(0, top), to: p.height, by: 2) {
                let row = p.base + y * p.row
                var run = 0, was = -1
                for x in 0...p.width {
                    var hit = -1
                    if x < p.width {
                        let b = Int(row[x * 4]), g = Int(row[x * 4 + 1]), r = Int(row[x * 4 + 2])
                        if rough[cell(r, g, b)] {
                            hit = parts.firstIndex { abs(r - $0.r) <= 2 && abs(g - $0.g) <= 2 && abs(b - $0.b) <= 2 } ?? -1
                        }
                    }
                    if hit == was { run += 1; continue }
                    if was >= 0, run >= 4 {
                        let s = x - run, e = x - 1
                        // The frame of a chosen box may run through it.
                        if let k = open[was].firstIndex(where: { y - $0.y1 <= 12 && abs($0.x1 - e) <= 2 }) {
                            open[was][k].x0 = min(open[was][k].x0, s)
                            open[was][k].y1 = y
                        } else {
                            open[was].append(ColorBlock(x0: s, y0: y, x1: e, y1: y))
                        }
                    }
                    (was, run) = (hit, 1)
                }
            }
        }
        return open.map { $0.filter { $0.height >= 7 }.max { $0.area < $1.area } }
    }

    /// Did a text cursor come to the left edge of this block? Whatever its colour. Only a thin
    /// line is one: when the word was chosen, typing would replace it.
    func hasCaret(_ now: Pixels, before: Pixels) -> Bool {
        guard now.width == before.width, now.height == before.height, y1 < now.height else { return false }
        var lines: [Int] = []
        for x in max(0, x0 - 20)...min(now.width - 1, x0 + 4) {
            var changed = 0
            for y in y0...y1 {
                let a = now.base + y * now.row + x * 4, b = before.base + y * before.row + x * 4
                if (0..<3).reduce(0, { $0 + abs(Int(a[$1]) - Int(b[$1])) }) > 90 { changed += 1 }
            }
            if Double(changed) > 0.7 * Double(height) { lines.append(x) }
        }
        return lines.count <= 8 && lines.contains { $0 >= x0 - 6 }
    }

    /// Is a text cursor there already: a line of one colour as high as the block, on another ground?
    func hasLine(_ now: Pixels) -> Bool {
        guard y1 < now.height, x1 < now.width, x0 >= 16 else { return false }
        let color = { (x: Int, y: Int) in (0..<3).map { Int(now.base[y * now.row + x * 4 + $0]) } }
        let far = { (a: [Int], b: [Int]) in zip(a, b).reduce(0) { $0 + abs($1.0 - $1.1) } }
        // The corner over the letters before it is empty.
        let ground = color(x0 - 8, y0 + 1), block = color(x1 - 2, (y0 + y1) / 2)
        for x in x0 - 6...x0 + 4 {
            let line = color(x, (y0 + y1) / 2)
            guard far(line, ground) > 150, far(line, block) > 150 else { continue }
            if Double((y0...y1).filter { far(color(x, $0), line) < 60 }.count) > 0.84 * Double(height) { return true }
        }
        return false
    }

    /// Are there other letters in front of it? In a centred line the block may be where it was
    /// although something was typed. Not looked at: the text cursor, and the line under a wrong word.
    func hasNewText(_ now: Pixels, before: Pixels) -> Bool {
        let columns = max(0, x0 - 2 * height)..<max(0, x0 - 8), rows = (y0 + height / 8)..<(y0 + height * 3 / 4)
        guard now.width == before.width, now.height == before.height, y1 < now.height, !columns.isEmpty, !rows.isEmpty else { return false }
        var changed = 0
        for y in rows { for x in columns {
            let a = now.base + y * now.row + x * 4, b = before.base + y * before.row + x * 4
            if (0..<3).reduce(0, { $0 + abs(Int(a[$1]) - Int(b[$1])) }) > 90 { changed += 1 }
        } }
        return 16 * changed > columns.count * rows.count
    }
}

/// Blue, green, red and a fourth byte for every pixel.
struct Pixels { let base: UnsafePointer<UInt8>, width: Int, height: Int, row: Int }

/// What a window shows, picture by picture; also when something is in front of it.
final class WindowEyes: NSObject, SCStreamOutput {
    /// Kept as long as someone looks at it.
    final class Picture {
        let number: Int, pixels: Pixels
        private let buffer: CVPixelBuffer
        init?(_ b: CVPixelBuffer, _ n: Int) {
            CVPixelBufferLockBaseAddress(b, .readOnly)
            guard let base = CVPixelBufferGetBaseAddress(b) else { CVPixelBufferUnlockBaseAddress(b, .readOnly); return nil }
            (buffer, number) = (b, n)
            pixels = Pixels(base: UnsafePointer(base.assumingMemoryBound(to: UInt8.self)), width: CVPixelBufferGetWidth(b), height: CVPixelBufferGetHeight(b), row: CVPixelBufferGetBytesPerRow(b))
        }
        deinit { CVPixelBufferUnlockBaseAddress(buffer, .readOnly) }
    }

    static let scale = 2.0
    let frame: CGRect, window: CGWindowID
    private let news = NSCondition(), queue = DispatchQueue(label: "freefall.live.eyes", qos: .userInitiated)
    private var stream: SCStream?, newest: Picture?, count = 0

    /// The window of this process that has the keyboard. Not on the main thread.
    init?(pid: pid_t, frame wanted: CGRect) {
        var found: SCWindow?
        let done = DispatchSemaphore(value: 0)
        Task.detached {
            let all = try? await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: true)
            found = all?.windows.first { $0.owningApplication?.processID == pid && abs($0.frame.minX - wanted.minX) < 3 && abs($0.frame.width - wanted.width) < 3 && abs($0.frame.height - wanted.height) < 3 }
            done.signal()
        }
        guard done.wait(timeout: .now() + 5) == .success, let found else { return nil }
        (frame, window) = (found.frame, found.windowID)
        super.init()
        let c = SCStreamConfiguration()
        (c.width, c.height) = (Int(frame.width * Self.scale), Int(frame.height * Self.scale))
        c.showsCursor = false
        c.ignoreShadowsSingleWindow = true
        c.pixelFormat = kCVPixelFormatType_32BGRA
        c.colorSpaceName = CGColorSpace.sRGB
        c.minimumFrameInterval = CMTime(value: 1, timescale: 60)
        c.queueDepth = 6
        let s = SCStream(filter: SCContentFilter(desktopIndependentWindow: found), configuration: c, delegate: nil)
        guard (try? s.addStreamOutput(self, type: .screen, sampleHandlerQueue: queue)) != nil else { return nil }
        stream = s
        s.startCapture { [weak self] e in if e != nil { self?.close() } }
        guard next(after: 0, within: 4) != nil else { close(); return nil }
    }
    deinit { stream?.stopCapture { _ in } }

    func close() {
        news.lock()
        let s = stream
        stream = nil
        newest = nil
        news.broadcast()
        news.unlock()
        s?.stopCapture { _ in }
    }

    /// The newest picture that came after picture n. A window that does not change sends none.
    func next(after n: Int, within seconds: Double) -> Picture? {
        let end = Date().addingTimeInterval(seconds)
        news.lock()
        defer { news.unlock() }
        while newest == nil || newest!.number <= n {
            if stream == nil || !news.wait(until: end) { return nil }
        }
        return newest
    }
    var now: Picture? { news.lock(); defer { news.unlock() }; return newest }

    func stream(_ stream: SCStream, didOutputSampleBuffer sb: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .screen, let info = (CMSampleBufferGetSampleAttachmentsArray(sb, createIfNecessary: false) as? [[SCStreamFrameInfo: Any]])?.first,
              info[.status] as? Int == SCFrameStatus.complete.rawValue, let b = sb.imageBuffer else { return }
        news.lock()
        count += 1
        if self.stream != nil, let p = Picture(b, count) { newest = p }
        news.broadcast()
        news.unlock()
    }

    func rect(_ b: ColorBlock) -> CGRect {
        CGRect(x: frame.minX + Double(b.x0) / Self.scale, y: frame.minY + Double(b.y0) / Self.scale, width: Double(b.width) / Self.scale, height: Double(b.height) / Self.scale)
    }
}

/// A text that is being typed: what is left, some words at a time.
struct TypedText {
    private(set) var left: Substring
    init(_ text: String) { left = Substring(text) }
    var isEmpty: Bool { left.isEmpty }

    /// The next words with the space before each; never a word in two.
    mutating func take(_ words: Int) -> String {
        var end = left.startIndex, n = 0
        while end < left.endIndex {
            var stop = end
            while stop < left.endIndex, left[stop] == " " { stop = left.index(after: stop) }
            while stop < left.endIndex, left[stop] != " " { stop = left.index(after: stop) }
            (end, n) = (stop, n + 1)
            if n == words { break }
        }
        defer { left = left[end...] }
        return String(left[..<end])
    }
}

/// Google Docs and Google Slides in Firefox (`web.live`). There is one keyboard and one
/// mouse, so the writers take turns, each for a few words; before every key Buddy
/// makes sure that its own file is in front, and before every text that the text cursor
/// is at the right place. When the user takes the mouse or another window, it waits.
public final class LiveWeb: LiveWork {
    static let browser = "org.mozilla.firefox"
    private static let site = "https://docs.google.com/"
    private enum Halt: Error { case because(String) }

    /// Buddy's own file in the browser: only there is anything typed.
    private final class Sheet {
        let app: String, address: String
        var eyes: WindowEyes?, page = 0, pointer: CGPoint?
        init(app: String, address: String) { (self.app, self.address) = (app, address) }
        func isShown(_ url: String) -> Bool { LiveWeb.isOwn(url, address, slide: page) }
    }
    private var sheet: Sheet?, home: CGPoint?
    private let source: CGEventSource? = {
        let s = CGEventSource(stateID: .privateState)
        s?.userData = Freefall.eventTag
        return s
    }()

    public init() { super.init(Office(id: Self.browser, file: "")) }
    override func forget() {
        sheet?.eyes?.close()
        sheet = nil
        if let home { CGWarpMouseCursorPosition(home) }  // where the user left it
        home = nil
    }

    /// The file's own address, and the slide that may be typed on (0: any).
    static func isOwn(_ url: String, _ address: String, slide: Int) -> Bool {
        guard url.hasPrefix(address) else { return false }
        return slide == 0 || url.hasSuffix("#slide=id.p\(slide)")
    }
    /// "https://docs.google.com/presentation/d/<id>/" of a file's address.
    static func file(_ url: String, _ kind: String) -> String? {
        let start = site + kind + "/d/"
        guard url.hasPrefix(start), let end = url.dropFirst(start.count).firstIndex(of: "/"), end > url.index(url.startIndex, offsetBy: start.count) else { return nil }
        return String(url[...end])
    }

    /// On the main thread; `reply` comes there too.
    public func run(_ m: WebLive, reply: @escaping (SlidesResult) -> Void) {
        if m.op == "stop" { return stop() }
        run(m.query_id, m.op, reply) { [self] mine in
            do {
                switch m.op {
                case "open": try open(m, mine)
                case "type": try type(m, mine)
                default: return ("unknown", nil)
                }
                return (nil, nil)
            } catch Halt.because(let why) {
                return (alive(mine) ? why : "stopped", nil)
            } catch { return ("failed", nil) }
        }
    }

    // MARK: - The browser

    private var root: AXUIElement? {
        guard let app = office.app else { return nil }
        let e = AXUIElementCreateApplication(app.processIdentifier)
        AXUIElementSetMessagingTimeout(e, 2)
        return e
    }
    private var window: AXUIElement? {
        guard let root, let w = Office.value(root, kAXFocusedWindowAttribute), CFGetTypeID(w) == AXUIElementGetTypeID() else { return nil }
        return (w as! AXUIElement)
    }
    private static func text(_ e: AXUIElement, _ key: String) -> String { Office.value(e, key) as? String ?? "" }
    private static func children(_ e: AXUIElement) -> [AXUIElement] { Office.value(e, kAXChildrenAttribute) as? [AXUIElement] ?? [] }

    /// The address of the page in the window that has the keyboard, read anew each time.
    private var address: String {
        guard let window else { return "" }
        var found = ""
        func go(_ e: AXUIElement, _ depth: Int) {
            guard found.isEmpty, depth < 15 else { return }
            if Self.text(e, kAXRoleAttribute) == "AXWebArea" {
                if let u = (Office.value(e, "AXURL") as? NSURL)?.absoluteString, u.hasPrefix("http") { found = u }
                return
            }
            for c in Self.children(e) { go(c, depth + 1) }
        }
        go(window, 0)
        return found
    }
    private func element(_ label: String) -> CGRect? {
        guard let window else { return nil }
        var found: CGRect?
        let end = Date().addingTimeInterval(4)
        func go(_ e: AXUIElement, _ depth: Int) {
            guard found == nil, depth < 50, Date() < end else { return }
            if [kAXTitleAttribute, kAXDescriptionAttribute].contains(where: { Self.text(e, $0).trimmingCharacters(in: .whitespaces) == label }) {
                let f = Office.frame(e)
                if f.width > 4, f.height > 4 { found = f; return }
            }
            for c in Self.children(e) { go(c, depth + 1) }
        }
        go(window, 0)
        return found
    }
    private var isActive: Bool { office.app?.isActive == true }

    private func need(_ test: Bool, _ why: String) throws { if !test { throw Halt.because(why) } }
    private func until(_ seconds: Double, _ mine: Int, _ why: String, _ test: () -> Bool) throws { try need(wait(seconds, mine, test), why) }

    // MARK: - Mouse and keyboard

    private func key(_ code: CGKeyCode, _ flags: CGEventFlags = [], system: Bool = false) {
        for down in [true, false] {
            guard let e = CGEvent(keyboardEventSource: source, virtualKey: code, keyDown: down) else { return }
            e.flags = flags
            send(e, system: system)
        }
        usleep(12_000)
    }
    private func write(_ text: String) {
        var rest = Array(text.utf16)
        while !rest.isEmpty {
            var n = min(18, rest.count)
            if n < rest.count, UTF16.isLeadSurrogate(rest[n - 1]) { n -= 1 }
            var part = Array(rest[..<n])
            rest.removeFirst(n)
            for down in [true, false] {
                guard let e = CGEvent(keyboardEventSource: source, virtualKey: 0, keyDown: down) else { return }
                e.flags = []
                e.keyboardSetUnicodeString(stringLength: n, unicodeString: &part)
                send(e, system: false)
            }
            usleep(8000)
        }
    }
    private func send(_ e: CGEvent, system: Bool) {
        e.setIntegerValueField(.eventSourceUserData, value: Freefall.eventTag)
        if system { e.post(tap: .cghidEventTap) } else if let pid = office.app?.processIdentifier { e.postToPid(pid) }
    }
    /// A real click: Firefox takes no others. The pointer stays there.
    private func click(_ p: CGPoint) {
        for type in [CGEventType.mouseMoved, .leftMouseDown, .leftMouseUp] {
            guard let e = CGEvent(mouseEventSource: source, mouseType: type, mouseCursorPosition: p, mouseButton: .left) else { return }
            e.flags = []  // the keys before it may have left a Command behind
            if type != .mouseMoved { e.setIntegerValueField(.mouseEventClickState, value: 1) }
            send(e, system: true)
            usleep(12_000)
        }
        sheet?.pointer = p
    }
    private func press(_ label: String, _ mine: Int, at address: String) throws {
        var f: CGRect?
        try until(15, mine, "no_button") { f = isActive ? element(label) : nil; return f != nil }
        try need(isActive && self.address.hasPrefix(address), "not_in_front")
        click(CGPoint(x: f!.midX, y: f!.midY))
    }

    // MARK: - The file goes in

    private func open(_ m: WebLive, _ mine: Int) throws {
        guard let path = m.path, let name = m.name, let app = m.app, ["docs", "slides"].contains(app), FileManager.default.fileExists(atPath: path) else { throw Halt.because("invalid") }
        try need(!ClockControl.locked, "screen_locked")
        guard let browser = NSWorkspace.shared.urlForApplication(withBundleIdentifier: Self.browser) else { throw Halt.because("no_app") }
        let kind = app == "docs" ? "document" : "presentation", start = Self.site + kind + "/"
        let how = NSWorkspace.OpenConfiguration()
        how.addsToRecentItems = false
        locked { home = CGEvent(source: nil)?.location }
        NSWorkspace.shared.open([URL(string: start + "u/0/")!], withApplicationAt: browser, configuration: how) { _, _ in }
        try until(30, mine, "not_opened") { let a = address; return isActive && (a.hasPrefix(start) && Self.file(a, kind) == nil || a.contains("accounts.google.com")) }
        try need(!address.contains("accounts.google.com"), "signed_out")
        try press("Open file picker", mine, at: start)
        try press("Upload", mine, at: start)
        try press("Browse", mine, at: start)
        try choose(path, mine)
        let title = (name as NSString).deletingPathExtension
        var own: String?, shown = ""
        let there = { [self] in
            guard let w = window else { return false }
            shown = Self.text(w, kAXTitleAttribute)
            own = shown.hasPrefix(title) ? Self.file(address, kind) : nil
            return own != nil
        }
        try until(60, mine, "not_uploaded", there)
        // Google is still turning it into its own kind of file: nothing can be typed until the ending is gone from its
        // name. (With another setting in Google Drive it stays an Office file, and keeps it.)
        _ = wait(20, mine) { there() && !shown.hasPrefix(name) }
        usleep(600_000)
        try need(there(), "not_in_front")
        let made = Sheet(app: app, address: own!)
        try need(ifAlive(mine) { sheet = made }, "stopped")
    }

    /// The file window of macOS. It opens this file or none: the user's own are next to it.
    private func choose(_ path: String, _ mine: Int) throws {
        let isPanel = { [self] in window.map { Self.text($0, kAXIdentifierAttribute) == "open-panel" } ?? false }
        try until(8, mine, "no_file_window", isPanel)
        guard let panel = window else { throw Halt.because("no_file_window") }
        var done = false
        defer { if !done, isPanel(), isActive { key(53, system: true); usleep(200_000); if isPanel() { key(53, system: true) } } }
        try need(isActive, "not_in_front")
        key(5, [.maskCommand, .maskShift], system: true)
        var field: AXUIElement?
        try until(5, mine, "no_path_field") {
            guard let root, let f = Office.value(root, kAXFocusedUIElementAttribute), CFGetTypeID(f) == AXUIElementGetTypeID() else { return false }
            field = (f as! AXUIElement)
            return Self.text(field!, kAXIdentifierAttribute) == "PathTextField"
        }
        AXUIElementSetAttributeValue(field!, kAXValueAttribute as CFString, path as CFString)
        usleep(400_000)
        try need(isActive && Self.text(field!, kAXValueAttribute) == path, "wrong_path")
        key(36, system: true)
        var button: AXUIElement?
        try until(6, mine, "wrong_file") {
            var chosen: [String] = []
            button = nil
            func go(_ e: AXUIElement, _ depth: Int) {
                guard depth < 14 else { return }
                let role = Self.text(e, kAXRoleAttribute)
                if role == kAXButtonRole, Self.text(e, kAXTitleAttribute) == "Open", Office.value(e, kAXEnabledAttribute) as? Bool == true { button = e }
                for key in [kAXSelectedChildrenAttribute, kAXSelectedRowsAttribute] where ["AXList", "AXOutline", "AXTable", "AXBrowser"].contains(role) && Self.text(e, kAXSubroleAttribute) != "AXSourceList" {
                    chosen += (Office.value(e, key) as? [AXUIElement] ?? []).map(Self.fileName)
                }
                for c in Self.children(e) { go(c, depth + 1) }
            }
            go(panel, 0)
            let files = chosen.filter { !$0.isEmpty }
            return button != nil && !files.isEmpty && files.allSatisfy { $0 == (path as NSString).lastPathComponent }
        }
        try need(AXUIElementPerformAction(button!, kAXPressAction as CFString) == .success, "wrong_file")
        done = true
    }
    /// The file an item of the file window stands for; "" for a folder in its side bar.
    private static func fileName(_ e: AXUIElement) -> String {
        var name = ""
        func go(_ e: AXUIElement, _ depth: Int) {
            guard name.isEmpty, depth < 6 else { return }
            name = text(e, "AXFilename")
            for c in children(e) { go(c, depth + 1) }
        }
        go(e, 0)
        return name
    }

    // MARK: - The typing

    /// Buddy's file is in front and the user does not use the mouse. Waits for both.
    private func ready(_ s: Sheet, _ mine: Int) throws {
        var hidden = false
        try until(120, mine, "not_in_front") {
            let ok = isActive && s.isShown(address)
            if ok == hidden { hidden = !ok; if hidden { DispatchQueue.main.async { [cursors] in cursors.map = nil } } }
            return ok
        }
        while let p = s.pointer, let q = CGEvent(source: nil)?.location, hypot(p.x - q.x, p.y - q.y) > 3 {
            try need(alive(mine), "stopped")
            s.pointer = q
            usleep(1_200_000)
        }
        let isSeen = { [self] in window.map { Office.frame($0) } == s.eyes?.frame }
        var tries = 0
        while hidden || s.eyes == nil || !isSeen() {
            // For a moment a tooltip can be the window, or none.
            if !hidden, s.eyes != nil {
                usleep(200_000)
                if isSeen() { break }
            }
            s.eyes?.close()
            s.eyes = nil
            if let app = office.app, let w = window { s.eyes = WindowEyes(pid: app.processIdentifier, frame: Office.frame(w)) }
            try need(alive(mine), "stopped")
            if s.eyes != nil { break }
            tries += 1
            try need(tries < 8, "cannot_see")
            usleep(300_000)
        }
    }

    private func turn(to page: Int, _ s: Sheet, _ mine: Int) throws {
        s.page = 0
        try ready(s, mine)
        for _ in 0..<60 where !Self.isOwn(address, s.address, slide: page) {
            try ready(s, mine)
            let now = address, n = now.range(of: "#slide=id.p").flatMap { Int(now[$0.upperBound...]) } ?? 1
            key(53); key(53)
            key(n < page ? 121 : 116)  // page down, page up
            _ = wait(1.5, mine) { address != now }
        }
        s.page = page
        try need(Self.isOwn(address, s.address, slide: page), "no_slide")
    }

    private func type(_ m: WebLive, _ mine: Int) throws {
        guard let s = locked({ sheet }), let spots = m.spots else { throw Halt.because("not_open") }
        if s.app == "slides" { try turn(to: m.page ?? 1, s, mine) } else { try ready(s, mine) }
        guard !spots.isEmpty else { usleep(700_000); return }
        let colors = spots.map { Int($0.color, radix: 16) ?? 0 }
        var texts = spots.map { TypedText($0.text) }, size = [Int](repeating: 0, count: spots.count)
        var seen = [ColorBlock?](repeating: nil, count: spots.count), gone = Set<Int>(), picture: WindowEyes.Picture?
        var typed = false, caret: Int?, inBox = false  // the text the text cursor is in; is it in any

        func look(_ p: WindowEyes.Picture) {
            picture = p
            seen = ColorBlock.find(p.pixels, colors, top: Int(100 * WindowEyes.scale))
            for k in seen.indices {
                if let b = seen[k], 8 * b.area < size[k] { seen[k] = nil }  // that is the small slide in the side bar (1/25)
                size[k] = max(size[k], seen[k]?.area ?? 0)
            }
            guard s.app == "docs" else { return }
            // Half under an edge, or where Google's buttons float: not before the page moved.
            let whole = seen.compactMap { $0?.height }.max() ?? 0, end = p.pixels.height - Int(80 * WindowEyes.scale)
            for k in seen.indices { if let b = seen[k], b.y1 > end || 4 * b.height < 3 * whole { seen[k] = nil } }
        }
        /// Looks until it is so. Every new picture is looked at once.
        func see(_ seconds: Double, _ test: () -> Bool) -> Bool {
            let end = Date().addingTimeInterval(seconds)
            if let now = s.eyes?.now, now.number != picture?.number { look(now) }
            while !test() {
                let left = end.timeIntervalSinceNow
                guard left > 0, alive(mine), let p = s.eyes?.next(after: picture?.number ?? 0, within: min(left, 0.25)) else {
                    if left > 0, alive(mine) { continue }
                    return false
                }
                look(p)
            }
            return true
        }
        func current(_ w: Int) -> Int? { spots.indices.first { spots[$0].writer == w && !gone.contains($0) } }
        func show() {
            guard let eyes = s.eyes else { return }
            let hands: [(Int, CGRect)] = Set(spots.map(\.writer)).compactMap { w in current(w).flatMap { seen[$0] }.map { (w, eyes.rect($0)) } }
            let corner = eyes.frame.origin
            DispatchQueue.main.async { [self] in
                guard alive(mine) else { return }
                cursors.map = SlideMap(corner: corner)
                for h in cursors.hands.indices {
                    guard let r = hands.first(where: { $0.0 == h })?.1 else { cursors.leave(h); continue }
                    cursors.go(h, to: SlidesPlace(x: r.minX - corner.x, y: r.minY - corner.y, w: r.width, h: r.height), doing: "Writing")
                }
            }
        }
        /// Part of the window's height; down is less than nothing.
        func scroll(_ part: Double) {
            guard let eyes = s.eyes else { return }
            let middle = CGPoint(x: eyes.frame.midX, y: eyes.frame.midY)
            if let e = CGEvent(mouseEventSource: source, mouseType: .mouseMoved, mouseCursorPosition: middle, mouseButton: .left) { e.flags = []; send(e, system: true); s.pointer = middle }
            if let e = CGEvent(scrollWheelEvent2Source: source, units: .pixel, wheelCount: 1, wheel1: Int32(eyes.frame.height * part), wheel2: 0, wheel3: 0) { send(e, system: true) }
            _ = see(0.4) { false }
        }
        /// Puts the text cursor in front of block k. False: the block went out of sight.
        func place(_ k: Int) throws -> Bool {
            for n in 0..<(typed ? 4 : 12) {  // a page that was just opened may not take clicks yet
                try ready(s, mine)
                if s.app == "slides", inBox {  // out of the last one: Google's buttons under it may cover this one
                    key(53); key(53)
                    usleep(90_000)  // keys and clicks come on different ways: a late Escape would undo the click
                }
                inBox = true
                guard see(s.app == "docs" ? 0.3 : 1.5, { seen[k] != nil }), let b = seen[k], let before = picture, let eyes = s.eyes else { caret = nil; return false }
                let r = eyes.rect(b)
                try ready(s, mine)
                click(CGPoint(x: r.minX + 0.5, y: r.minY + r.height * 0.68))
                if see(0.8, { seen[k].map { $0.isAt(b) } == true && (b.hasCaret(picture!.pixels, before: before.pixels) || n > 0 && b.hasLine(picture!.pixels)) }) { caret = k; typed = true; return true }
                if s.app == "slides" { key(120) }  // F2: into the text of a box that is only chosen
                usleep(100_000)  // sooner it would be a double click
            }
            throw Halt.because("no_caret")
        }

        try need(see(6) { seen.contains { $0 != nil } } || s.app == "docs", "no_blocks")
        _ = see(0.6) { !seen.contains { $0 == nil } }
        show()
        var last = -1, lost = 0, missed = 0
        let writers = Set(spots.map(\.writer)).sorted(), words = s.app == "docs" ? 10 : 5
        while gone.count < spots.count {
            // The next writer whose place can be seen.
            guard let w = (writers.filter { $0 > last } + writers.filter { $0 <= last }).first(where: { current($0).flatMap { seen[$0] } != nil }), let k = current(w) else {
                lost += 1
                try need(lost < (s.app == "docs" ? 40 : 4), "lost_block")
                try ready(s, mine)
                caret = nil
                if s.app == "docs" {  // the text goes on further down, or it was passed
                    scroll(lost > 25 ? 0.4 : -0.4)
                } else {  // Google's buttons under the box may cover it
                    key(53); key(53)
                    inBox = false
                }
                _ = see(0.6) { false }
                show()
                continue
            }
            (last, lost) = (w, 0)
            if caret != k, try !place(k) {
                missed += 1
                try need(missed < 12, "lost_block")
                continue
            }
            missed = 0
            if !texts[k].isEmpty {
                guard let from = seen[k], let before = picture else { caret = nil; continue }
                try ready(s, mine)
                write(texts[k].take(words))
                var tries = 0
                while !see(1, { seen[k].map { !$0.isAt(from) } == true }) {
                    if seen[k] != nil, from.hasNewText(picture!.pixels, before: before.pixels) { break }
                    tries += 1
                    try need(tries < 5, "not_typed")
                    try ready(s, mine)
                    guard seen[k] == nil else { continue }
                    if s.app == "docs" { scroll(tries < 4 ? -0.3 : 0.5) } else if caret != nil {  // it went on below what can be seen
                        key(53); key(53)  // the box's handles are over it
                        (caret, inBox) = (nil, false)
                    }
                }
                // Until all of it is there and the lines are in place: the next click must not come before.
                var still = seen
                while see(s.app == "docs" ? 0.11 : 0.04, { zip(seen, still).contains { $0.0 != nil && $0.1 != nil && !$0.0!.isAt($0.1!) } }) { still = seen }
            }
            if texts[k].isEmpty {
                // Out of sight, or left: its turn comes again, and then only the block is taken away.
                guard caret == k, let b = seen[k] else { caret = nil; show(); continue }
                try ready(s, mine)
                key(124, .maskShift)
                key(51)
                try need(see(3) { seen[k].map { !$0.isAt(b) } ?? true }, "block_stays")
                gone.insert(k)
                caret = nil
            }
            show()
        }
        if s.app == "slides" { try ready(s, mine); key(53); key(53); usleep(90_000) }
    }
}
