import AppKit
import ApplicationServices
import FreefallCore

/// PowerPoint through Apple events, by the presentation's name (personal build):
/// nothing is ever done to "the front presentation", which may be the user's own.
enum PowerPoint {
    static let id = "com.microsoft.Powerpoint"
    typealias Event = NSAppleEventDescriptor
    struct Failure: Error { let code: Int }

    static func code(_ s: String) -> OSType { s.utf8.reduce(0) { $0 << 8 | OSType($1) } }

    static func object(_ want: String, _ form: String, _ which: Event, of from: Event = .null()) -> Event {
        let r = Event.record()
        r.setDescriptor(Event(typeCode: code(want)), forKeyword: code("want"))
        r.setDescriptor(Event(enumCode: code(form)), forKeyword: code("form"))
        r.setDescriptor(which, forKeyword: code("seld"))
        r.setDescriptor(from, forKeyword: code("from"))
        return r.coerce(toDescriptorType: code("obj ")) ?? r
    }
    static func property(_ name: String, of from: Event) -> Event { object("prop", "prop", Event(typeCode: code(name)), of: from) }
    static func presentation(_ name: String) -> Event { object("pptP", "name", Event(string: name)) }
    static func slide(_ name: String, _ n: Int) -> Event { object("pSLD", "indx", Event(int32: Int32(n)), of: presentation(name)) }
    /// Text boxes go by the name Buddy gave them, so one of the user's own is never touched.
    static func frame(_ name: String, _ n: Int, _ box: String) -> Event { property("TxTF", of: object("pShp", "name", Event(string: box), of: slide(name, n))) }
    static func words(_ name: String, _ n: Int, _ box: String) -> Event { property("TObj", of: frame(name, n, box)) }

    @discardableResult
    static func send(_ kind: String, _ object: Event?, _ more: [(String, Event)] = [], suite: String = "core", to app: String = id, timeout: Double = 8) throws -> Event? {
        let e = Event(eventClass: code(suite), eventID: code(kind), targetDescriptor: Event(bundleIdentifier: app),
                      returnID: AEReturnID(kAutoGenerateReturnID), transactionID: AETransactionID(kAnyTransactionID))
        if let object { e.setParam(object, forKeyword: keyDirectObject) }
        for (key, value) in more { e.setParam(value, forKeyword: code(key)) }
        let reply = try e.sendEvent(options: [.waitForReply, .neverInteract], timeout: timeout)
        if let n = reply.paramDescriptor(forKeyword: AEKeyword(keyErrorNumber))?.int32Value, n != 0 { throw Failure(code: Int(n)) }
        return reply.paramDescriptor(forKeyword: keyDirectObject)
    }

    static func text(_ name: String, _ n: Int, _ box: String) -> String? { (try? send("getd", property("pTdT", of: words(name, n, box))))??.stringValue }
    static func set(_ what: Event, _ value: Event) throws { try send("setd", what, [("data", value)]) }
    static func setText(_ name: String, _ n: Int, _ box: String, _ text: String) throws { try set(property("pTdT", of: words(name, n, box)), Event(string: text)) }
    static func count(_ what: String, in object: Event) -> Int? { (try? send("cnte", object, [("kocl", Event(typeCode: code(what)))]))?.map { Int($0.int32Value) } }

    private static func record(_ pairs: [(String, Event)]) -> Event {
        let r = Event.record()
        for (key, value) in pairs { r.setDescriptor(value, forKeyword: code(key)) }
        return r
    }
    private static func place(_ r: CGRect) -> [(String, Event)] {
        [("plft", Event(double: r.minX)), ("ptop", Event(double: r.minY)), ("pwid", Event(double: r.width)), ("hght", Event(double: r.height))]
    }
    static func addSlide(_ name: String) throws {
        let end = record([("kobj", presentation(name)), ("kpos", Event(enumCode: code("end ")))])
        try send("crel", nil, [("kocl", Event(typeCode: code("pSLD"))), ("insh", end.coerce(toDescriptorType: code("insl")) ?? end),
                               ("prdt", record([("sLYO", Event(enumCode: 0x00CD_000C))]))])  // the blank layout
    }
    /// Only in the presentation's own window.
    static func show(_ name: String, _ n: Int) throws {
        let view = property("pVEW", of: object("pDWn", "indx", Event(int32: 1), of: presentation(name)))
        try send("DWGs", view, [("#SLd", Event(int32: Int32(n)))], suite: "sPPT")
    }
    static func addPicture(_ name: String, _ n: Int, file: String, _ r: CGRect, called: String? = nil) throws {
        let more = called.map { [("pnam", Event(string: $0))] } ?? []
        try send("crel", nil, [("kocl", Event(typeCode: code("cD04"))), ("insh", slide(name, n)),
                               ("prdt", record([("AFLN", Event(string: file)), ("l2Fl", Event(boolean: false)), ("SwFl", Event(boolean: true))] + place(r) + more))])
    }
    /// An empty text box that has the look of the words to come.
    static func addBox(_ name: String, _ n: Int, _ box: String, _ p: SlidesPlace) throws {
        // A new box has these edges around its text.
        let r = CGRect(x: p.x - 7.2, y: p.y - 3.6, width: p.w + 14.4, height: p.h + 7.2)
        try send("crel", nil, [("kocl", Event(typeCode: code("cD07"))), ("insh", slide(name, n)), ("prdt", record([("pnam", Event(string: box))] + place(r)))])
        let frame = frame(name, n, box), words = words(name, n, box), font = property("PpFc", of: words), lines = property("PpFT", of: words)
        try setText(name, n, box, " ")
        if let size = p.size { try set(property("Fsze", of: font), Event(double: size)) }
        if let c = p.color.flatMap({ UInt32($0, radix: 16) }) {
            let rgb = Event.list()
            for (k, shift) in [16, 8, 0].enumerated() { rgb.insert(Event(int32: Int32(c >> shift & 255)), at: k + 1) }
            try set(property("Fclr", of: font), rgb)
        }
        if p.bold == true { try set(property("bold", of: font), Event(boolean: true)) }
        if p.italic == true { try set(property("ital", of: font), Event(boolean: true)) }
        if let f = p.font { try set(property("fNMe", of: font), Event(string: f)) }
        if let s = p.space { try set(property("fSpc", of: font), Event(double: s)) }
        if let g = p.gap { try set(property("SpcB", of: lines), Event(double: g)) }
        if let a = p.align { try set(property("PFag", of: lines), Event(enumCode: a == "c" ? 0x00E7_0002 : 0x00E7_0003)) }
        if let a = p.anchor {
            try set(property("TfAs", of: frame), Event(enumCode: 0x00E5_0000))  // keeps its height
            try set(property("hght", of: object("pShp", "name", Event(string: box), of: slide(name, n))), Event(double: r.height))
            try set(property("TfVA", of: frame), Event(enumCode: a == "m" ? 0x00A0_0003 : 0x00A0_0004))
        }
    }
}

/// An Office app and its files by name, for the views below.
struct Office {
    let id: String, file: String  // the class of its files
    static let powerPoint = Office(id: PowerPoint.id, file: "pptP")
    static let word = Office(id: Word.id, file: "docu")
    private typealias Event = NSAppleEventDescriptor

    private func named(_ name: String) -> Event { PowerPoint.object(file, "name", Event(string: name)) }
    func isOpen(_ name: String) -> Bool {
        (try? PowerPoint.send("getd", PowerPoint.property("pnam", of: named(name)), to: id, timeout: 3))??.stringValue == name
    }
    func count() -> Int? { (try? PowerPoint.send("cnte", .null(), [("kocl", Event(typeCode: PowerPoint.code(file)))], to: id))?.map { Int($0.int32Value) } }
    func close(_ name: String) throws { try PowerPoint.send("clos", named(name), [("savo", Event(enumCode: PowerPoint.code("no  ")))], to: id) }

    var isInstalled: Bool { NSWorkspace.shared.urlForApplication(withBundleIdentifier: id) != nil }
    var app: NSRunningApplication? { NSRunningApplication.runningApplications(withBundleIdentifier: id).first { !$0.isTerminated } }

    /// Asks the user the first time; nil when Buddy may control the app.
    func refused() -> String? {
        let target = Event(bundleIdentifier: id)
        guard let desc = target.aeDesc else { return "failed" }
        return AEDeterminePermissionToAutomateTarget(desc, typeWildCard, typeWildCard, true) == noErr ? nil : "not_allowed"
    }

    // Its windows as Accessibility shows them: only read, except for closing Buddy's own page.

    static func value(_ e: AXUIElement, _ key: String) -> AnyObject? {
        var v: AnyObject?
        return AXUIElementCopyAttributeValue(e, key as CFString, &v) == .success ? v : nil
    }
    static func frame(_ e: AXUIElement) -> CGRect {
        var p = CGPoint.zero, s = CGSize.zero
        guard let a = value(e, kAXPositionAttribute), let b = value(e, kAXSizeAttribute), CFGetTypeID(a) == AXValueGetTypeID(), CFGetTypeID(b) == AXValueGetTypeID(),
              AXValueGetValue(a as! AXValue, .cgPoint, &p), AXValueGetValue(b as! AXValue, .cgSize, &s) else { return .zero }
        return CGRect(origin: p, size: s)
    }
    private static func titled(_ w: AXUIElement, _ name: String) -> Bool {
        let title = value(w, kAXTitleAttribute) as? String
        return title == name || title == (name as NSString).deletingPathExtension
    }
    private var root: AXUIElement? {
        guard let app else { return nil }
        let e = AXUIElementCreateApplication(app.processIdentifier)
        AXUIElementSetMessagingTimeout(e, 1.5)
        return e
    }
    func window(_ name: String) -> AXUIElement? { (root.flatMap { Self.value($0, kAXWindowsAttribute) } as? [AXUIElement])?.first { Self.titled($0, name) } }
    func isFront(_ name: String) -> Bool {
        guard app?.isActive == true else { return false }
        guard let root, let w = Self.value(root, kAXFocusedWindowAttribute), CFGetTypeID(w) == AXUIElementGetTypeID() else { return true }
        return Self.titled(w as! AXUIElement, name)
    }
    func closeWindow(_ name: String) {
        guard let w = window(name), let b = Self.value(w, kAXCloseButtonAttribute), CFGetTypeID(b) == AXUIElementGetTypeID() else { return }
        AXUIElementPerformAction(b as! AXUIElement, kAXPressAction as CFString)
    }
}

/// Where the slide is on the screen: its design is a picture that covers all of it.
struct SlideMap: Equatable {
    static let size = CGSize(width: 960, height: 540)
    let origin: CGPoint
    let scale: Double

    init?(design f: CGRect) {
        guard f.width > 40, f.height > 20, f.width < 20_000, f.height < 20_000, abs(f.minX) < 50_000, abs(f.minY) < 50_000 else { return nil }
        let across = f.width / Self.size.width, down = f.height / Self.size.height
        guard abs(across - down) < 0.02 * max(across, down) else { return nil }  // only a part of it is in sight
        scale = across
        origin = f.origin
    }
    /// Points of the screen itself, from this corner.
    init(corner: CGPoint) { (origin, scale) = (corner, 1) }
    func point(_ x: Double, _ y: Double) -> CGPoint { CGPoint(x: origin.x + x * scale, y: origin.y + y * scale) }
}

/// Work the user can watch in an Office app: Buddy's own new file opens, coloured
/// cursors fill it, and the finished file takes its place. Only a view: the brain
/// has the file, and opens it by itself when anything here fails.
public class LiveWork {
    /// Posted on main when a view opens: Buddy's own windows step aside.
    public static let began = Notification.Name("ai.freefall.live.began")

    let office: Office
    let events = DispatchQueue(label: "freefall.live")  // the app takes one change at a time
    let work = DispatchQueue(label: "freefall.live.work", qos: .userInitiated, attributes: .concurrent)
    let cursors = SlideCursors()
    private let lock = NSLock()
    private var turn = 0  // a stop or a newer page ends what an older one still does
    private var ending = false  // the finished file is there: no more typing

    init(_ office: Office) { self.office = office }

    func locked<T>(_ body: () -> T) -> T { lock.lock(); defer { lock.unlock() }; return body() }
    func alive(_ mine: Int) -> Bool { locked { turn == mine } }
    func typing(_ mine: Int) -> Bool { locked { turn == mine && !ending } }
    /// `body`, unless this work was stopped.
    func ifAlive(_ mine: Int, _ body: () -> Void) -> Bool { locked { if turn == mine { body() }; return turn == mine } }

    /// Does one step on the side. On the main thread; `reply` comes there too.
    func run(_ id: String, _ op: String, _ reply: @escaping (SlidesResult) -> Void, _ step: @escaping (Int) -> (String?, Bool?)) {
        if op == "open" {
            stop()
            NotificationCenter.default.post(name: Self.began, object: nil)
        }
        let mine = locked { turn }
        work.async {
            let (error, changed) = step(mine)
            DispatchQueue.main.async { reply(SlidesResult(query_id: id, ok: error == nil, error: error, changed: changed)) }
        }
    }

    /// The cursors go; what is in the app stays.
    public func stop() {
        locked { turn += 1; ending = false; forget() }
        cursors.end()
    }
    /// Inside the lock: the page is no longer Buddy's to change.
    func forget() {}

    func wait(_ seconds: Double, _ mine: Int, _ test: () -> Bool) -> Bool {
        let end = Date().addingTimeInterval(seconds)
        while alive(mine) {
            if test() { return true }
            if Date() > end { return false }
            usleep(60_000)
        }
        return false
    }

    private func openFile(_ path: String, activate: Bool) -> Bool {
        guard let app = NSWorkspace.shared.urlForApplication(withBundleIdentifier: office.id) else { return false }
        let how = NSWorkspace.OpenConfiguration()
        how.activates = activate
        how.addsToRecentItems = false
        NSWorkspace.shared.open([URL(fileURLWithPath: path)], withApplicationAt: app, configuration: how) { _, _ in }
        return true
    }

    /// Open Buddy's own file. nil when it is there.
    func open(_ path: String, _ name: String, _ mine: Int) -> String? {
        guard office.isInstalled else { return "no_app" }
        if ClockControl.locked { return "screen_locked" }
        // macOS answers for a running app only. Ask before the page is there, so a "no" leaves nothing behind.
        let running = office.app?.isFinishedLaunching == true
        if running, let no = office.refused() { return no }
        guard alive(mine) else { return "stopped" }
        // By its name Buddy finds the page again: never one that another file has.
        if running, events.sync(execute: { office.isOpen(name) }) { return "name_in_use" }
        guard openFile(path, activate: true) else { return "failed" }
        if !running {
            guard wait(25, mine, { office.app?.isFinishedLaunching == true }) else { return alive(mine) ? "not_opened" : "stopped" }
            if let no = office.refused() {
                _ = wait(5, mine) { office.window(name) != nil }
                office.closeWindow(name)
                return no
            }
        }
        guard wait(20, mine, { events.sync { office.isOpen(name) } }) else {
            if alive(mine) { return "not_opened" }
            // Stopped before a word was on it: an empty page is of no use to anyone.
            let end = Date().addingTimeInterval(5)
            while Date() < end {
                if events.sync(execute: { office.isOpen(name) && (try? office.close(name)) != nil }) { break }
                usleep(200_000)
            }
            return "stopped"
        }
        return nil
    }

    /// The finished file comes, Buddy's page goes. own: nobody else changed the page.
    func swap(_ path: String, _ name: String, for page: String, _ mine: Int, own: () -> Bool) -> (String?, Bool?) {
        locked { if turn == mine { ending = true } }
        DispatchQueue.main.async { [cursors] in cursors.leaveAll() }
        // The user clicked in and changed something: then the page is theirs and stays open too.
        let own = events.sync(execute: own)
        // Another file with this name may be open already, so its name alone says nothing.
        let before = events.sync { office.count() } ?? 0
        guard openFile(path, activate: office.app?.isActive == true) else { return ("failed", nil) }
        guard wait(15, mine, { events.sync { (office.count() ?? 0) > before && office.isOpen(name) } }) else { return (alive(mine) ? "not_opened" : "stopped", nil) }
        if own {
            usleep(350_000)  // the new window is drawn before the old one goes
            events.sync { try? office.close(page) }
        }
        DispatchQueue.main.sync { if alive(mine) { stop() } }
        return (nil, !own)
    }

    static func same(_ a: String?, _ b: String) -> Bool {
        let plain = { (s: String) in s.split(whereSeparator: \.isNewline).joined(separator: "\n") }
        return a.map(plain) == plain(b)
    }
}

/// Slides made in PowerPoint before the user's eyes (`slides.live`): coloured cursors
/// type the texts of every slide, and drawings appear when they are done.
public final class LiveSlides: LiveWork {
    private final class Page {
        let name: String
        var typed: [Int: [String: String]] = [:], shapes: [Int: Int] = [:], boxes = 0  // only on `events`
        var at = 1, spots: [Int: [SlidesPlace]] = [:]  // on main: the slide in sight, and what is still to be drawn
        init(name: String) { self.name = name }
    }
    private var page: Page?

    public init() { super.init(.powerPoint) }
    override func forget() { page = nil }

    /// On the main thread; `reply` comes there too.
    public func run(_ m: SlidesLive, reply: @escaping (SlidesResult) -> Void) {
        if m.op == "stop" { return stop() }
        run(m.query_id, m.op, reply) { [self] mine in
            switch m.op {
            case "open": (open(m, mine), nil)
            case "slide": (slide(m, mine), nil)
            case "picture": (picture(m, mine), nil)
            case "show": (show(m, mine), nil)
            case "swap": swap(m, mine)
            default: ("unknown", nil)
            }
        }
    }

    // MARK: - Steps

    private func open(_ m: SlidesLive, _ mine: Int) -> String? {
        guard let path = m.path, let name = m.name else { return "invalid" }
        if let error = open(path, name, mine) { return error }
        let page = Page(name: name)
        guard ifAlive(mine, { self.page = page }) else { return "stopped" }
        work.async { [self] in track(page, mine) }
        return nil
    }

    /// Keep the cursors on the slide while it changes, or its window moves, zooms or is behind another app.
    private func track(_ page: Page, _ mine: Int) {
        var design: AXUIElement?, last: SlideMap?, seen = Date.distantPast
        while alive(mine) {
            var map = design.flatMap { SlideMap(design: Office.frame($0)) }
            if map == nil {
                design = SlideFinder.design(page.name)
                map = design.flatMap { SlideMap(design: Office.frame($0)) }
            }
            if map != nil { (last, seen) = (map, Date()) }
            // Between two slides there is nothing to find for a moment: they are at the same place.
            let now = map ?? (Date().timeIntervalSince(seen) < 1.2 ? last : nil)
            let front = office.isFront(page.name)
            DispatchQueue.main.async { [cursors] in cursors.map = front ? now : nil }
            usleep(map == nil ? 200_000 : 150_000)
        }
    }

    private func slide(_ m: SlidesLive, _ mine: Int) -> String? {
        guard let page = locked({ page }), let n = m.slide, let design = m.path else { return "no_page" }
        let items = m.items ?? [], spots = m.spots ?? []
        let error = events.sync { () -> String? in
            guard typing(mine) else { return "stopped" }
            guard let there = PowerPoint.count("pSLD", in: PowerPoint.presentation(page.name)), n <= there + 1 else { return "no_slide" }
            do {
                if n > there { try PowerPoint.addSlide(page.name) }
                try PowerPoint.show(page.name, n)
                try PowerPoint.addPicture(page.name, n, file: design, CGRect(origin: .zero, size: SlideMap.size), called: "Design")
            } catch { return "failed" }
            page.shapes[n] = 1
            page.typed[n] = [:]
            return nil
        }
        if let error { return error }
        DispatchQueue.main.async { page.at = n; page.spots[n] = spots }
        let hands = Dictionary(grouping: items) { $0.helper ?? 0 }
        let group = DispatchGroup(), failed = NSLock()
        var errors = 0
        for h in SlideCursors.colors.indices {
            work.async(group: group) { [self] in
                for item in hands[h] ?? [] {
                    guard typing(mine), let text = item.text else { break }
                    DispatchQueue.main.async { self.cursors.go(h, to: item, doing: "Writing") }
                    let began = Date()
                    let box = events.sync { () -> String? in
                        guard typing(mine) else { return nil }
                        page.boxes += 1
                        let box = "Buddy \(page.boxes)"
                        page.shapes[n, default: 0] += 1
                        page.typed[n]?[box] = " "
                        do { try PowerPoint.addBox(page.name, n, box, item) } catch { return nil }
                        return box
                    }
                    guard let box else {
                        if typing(mine) { failed.lock(); errors += 1; failed.unlock() }
                        continue
                    }
                    usleep(UInt32(max(0, 0.16 - Date().timeIntervalSince(began)) * 1_000_000))  // the cursor arrives
                    DispatchQueue.main.async { self.cursors.press(h) }
                    for part in Self.typing(text) where typing(mine) {
                        let ok = events.sync { () -> Bool in
                            guard (try? PowerPoint.setText(page.name, n, box, part)) != nil else { return false }
                            page.typed[n]?[box] = part
                            return true
                        }
                        if !ok { failed.lock(); errors += 1; failed.unlock() }
                    }
                }
                DispatchQueue.main.async { if self.typing(mine), page.at == n { self.drawNext(h, page) } }
            }
        }
        group.wait()
        return !alive(mine) ? "stopped" : errors > 0 ? "failed" : nil
    }

    /// Look at another slide: a picture is still missing there.
    private func show(_ m: SlidesLive, _ mine: Int) -> String? {
        guard let page = locked({ page }), let n = m.slide else { return "no_page" }
        guard events.sync(execute: { typing(mine) && (try? PowerPoint.show(page.name, n)) != nil }) else { return "failed" }
        DispatchQueue.main.async { [self] in
            guard typing(mine) else { return }
            page.at = n
            for h in SlideCursors.colors.indices { drawNext(h, page) }
        }
        return nil
    }

    /// On main: the cursor moves over its next picture, as long as that is being drawn.
    private func drawNext(_ h: Int, _ page: Page) {
        if let next = page.spots[page.at]?.first(where: { $0.helper == h }) { cursors.go(h, to: next, doing: "Drawing", sketching: true) } else { cursors.rest(h) }
    }

    /// A text as it grows: a few steps, never in the middle of a letter.
    static func typing(_ text: String) -> [String] {
        let n = max(1, min(4, text.count / 12))
        return (1...n).map { $0 == n ? text : String(text.prefix(text.count * $0 / n)) }
    }

    private func picture(_ m: SlidesLive, _ mine: Int) -> String? {
        guard let page = locked({ page }), let path = m.path, let n = m.slide, let number = m.spot else { return "no_page" }
        var found: SlidesPlace?  // the spots come with the slide, sent just before
        _ = wait(4, mine) { found = DispatchQueue.main.sync { page.spots[n]?.first { $0.spot == number } }; return found != nil }
        guard let spot = found else { return "no_spot" }
        let error = events.sync { () -> String? in
            guard typing(mine) else { return "stopped" }
            do { try PowerPoint.addPicture(page.name, n, file: path, CGRect(x: spot.x, y: spot.y, width: spot.w, height: spot.h)) } catch { return "failed" }
            page.shapes[n, default: 0] += 1
            return nil
        }
        DispatchQueue.main.async { [self] in
            guard typing(mine) else { return }
            page.spots[n]?.removeAll { $0.spot == number }
            guard page.at == n, let h = spot.helper, cursors.isSketching(h) else { return }
            cursors.press(h)
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) { if self.typing(mine), page.at == n { self.drawNext(h, page) } }
        }
        return error
    }

    private func swap(_ m: SlidesLive, _ mine: Int) -> (String?, Bool?) {
        guard let page = locked({ page }), let path = m.path, let name = m.name, name != page.name else { return ("no_page", nil) }
        return swap(path, name, for: page.name, mine) {
            PowerPoint.count("pSLD", in: PowerPoint.presentation(page.name)) == max(1, page.shapes.count)
                && page.shapes.allSatisfy { PowerPoint.count("pShp", in: PowerPoint.slide(page.name, $0.key)) == $0.value }
                && page.typed.allSatisfy { n, boxes in boxes.allSatisfy { Self.same(PowerPoint.text(page.name, n, $0.key), $0.value) } }
        }
    }
}

enum SlideFinder {
    /// The design picture on the large slide: by its name, else by its shape and size.
    static func design(_ name: String) -> AXUIElement? {
        guard let w = Office.powerPoint.window(name) else { return nil }
        var named: AXUIElement?, best: (AXUIElement, Double)?
        func walk(_ e: AXUIElement, _ depth: Int) {
            guard named == nil else { return }
            let role = Office.value(e, kAXRoleAttribute) as? String
            if role == "AXLayoutItem" || role == "AXImage" {
                guard let map = SlideMap(design: Office.frame(e)) else { return }
                if Office.value(e, kAXDescriptionAttribute) as? String == "Design" { named = e }
                if best.map({ map.scale > $0.1 }) ?? true { best = (e, map.scale) }
                return
            }
            guard depth < 9, role != "AXToolbar", role != "AXTabGroup", role != "AXList", role != "AXGroup" || depth > 0 else { return }
            for c in Office.value(e, kAXChildrenAttribute) as? [AXUIElement] ?? [] { walk(c, depth + 1) }
        }
        walk(w, 0)
        return named ?? best?.0
    }
}

/// The coloured cursors: drawn over the slide, never the user's own pointer. Clicks go through.
final class SlideCursors {
    static let colors: [NSColor] = [.systemPink, .systemBlue, .systemOrange, .systemPurple, .systemGreen, .systemTeal, .systemBrown, NSColor(red: 0.75, green: 0.6, blue: 0, alpha: 1)]

    struct Hand {
        var at: CGPoint?  // on the slide, in points
        var place: SlidesPlace?
        var doing = "", sketching = false, press = 0.0, seen = 0.0
    }
    private(set) var hands = [Hand](repeating: Hand(), count: colors.count)
    var map: SlideMap? { didSet { if map != nil, panel == nil, hands.contains(where: { $0.place != nil }) { show() } } }
    private var panel: NSPanel?, timer: Timer?, time = 0.0

    func isSketching(_ h: Int) -> Bool { hands.indices.contains(h) && hands[h].sketching && hands[h].place != nil }

    func go(_ h: Int, to p: SlidesPlace, doing: String, sketching: Bool = false) {
        guard hands.indices.contains(h) else { return }
        if hands[h].at == nil { hands[h].at = CGPoint(x: p.x + p.w / 2, y: p.y + p.h + 60) }
        hands[h].place = p
        hands[h].doing = doing
        hands[h].sketching = sketching
        if panel == nil { show() }
    }
    func press(_ h: Int) { if hands.indices.contains(h) { hands[h].press = 1 } }
    /// Nothing to do for the moment: it stays where it is.
    func rest(_ h: Int) {
        guard hands.indices.contains(h) else { return }
        hands[h].doing = ""
        hands[h].sketching = false
    }
    func leave(_ h: Int) { if hands.indices.contains(h) { hands[h].place = nil } }
    func leaveAll() { for h in hands.indices { leave(h) } }

    func end() {
        timer?.invalidate()
        timer = nil
        if let panel { OwnWindows.set(panel.windowNumber, ignoresMouseEvents: false); panel.orderOut(nil) }
        panel = nil
        map = nil
        hands = [Hand](repeating: Hand(), count: Self.colors.count)
    }

    private func show() {
        guard map != nil else { return }
        let p = NSPanel(contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        p.level = NSWindow.Level(rawValue: NSWindow.Level.screenSaver.rawValue - 1)
        p.isOpaque = false
        p.backgroundColor = .clear
        p.hasShadow = false
        p.ignoresMouseEvents = true
        p.isReleasedWhenClosed = false
        p.hidesOnDeactivate = false
        p.collectionBehavior = [.canJoinAllSpaces, .stationary, .fullScreenAuxiliary, .ignoresCycle]
        p.sharingType = .readOnly  // also for who watches over a shared screen or in a recording
        p.contentView = Canvas(self)
        panel = p
        place()
        p.orderFrontRegardless()
        OwnWindows.set(p.windowNumber, ignoresMouseEvents: true)
        let t = Timer(timeInterval: 1.0 / 60, repeats: true) { [weak self] _ in self?.step(1.0 / 60) }
        RunLoop.main.add(t, forMode: .common)
        timer = t
    }

    /// The panel covers the display the slide is on.
    private var corner = CGPoint.zero
    private func place() {
        guard let panel, let map else { return }
        let middle = map.point(480, 270)
        for s in NSScreen.screens {
            guard let n = s.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber else { continue }
            let b = CGDisplayBounds(n.uint32Value)
            if b.contains(middle) || NSScreen.screens.count == 1 {
                corner = b.origin
                if panel.frame != s.frame { panel.setFrame(s.frame, display: false) }
                return
            }
        }
    }

    static func target(_ hand: Hand, _ h: Int, _ time: Double) -> CGPoint? {
        guard let p = hand.place else { return nil }
        guard hand.sketching else { return CGPoint(x: p.x + min(p.w * 0.45, 90), y: p.y + p.h * 0.6) }
        let t = time + Double(h) * 1.7
        return CGPoint(x: p.x + p.w * (0.5 + 0.27 * cos(t * 2.3)), y: p.y + p.h * (0.5 + 0.24 * sin(t * 3.4)))
    }

    func step(_ dt: Double) {
        time += dt
        for h in hands.indices {
            if let to = Self.target(hands[h], h, time), let at = hands[h].at { hands[h].at = CGPoint(x: at.x + (to.x - at.x) * 0.2, y: at.y + (to.y - at.y) * 0.2) }
            hands[h].press = max(0, hands[h].press - 0.05)
            hands[h].seen += ((hands[h].place != nil && map != nil ? 1 : 0) - hands[h].seen) * 0.18
        }
        place()
        panel?.contentView?.needsDisplay = true
    }

    private final class Canvas: NSView {
        weak var owner: SlideCursors?
        init(_ o: SlideCursors) { owner = o; super.init(frame: .zero) }
        required init?(coder: NSCoder) { nil }
        override var isFlipped: Bool { true }
        private var last: SlideMap?

        override func draw(_ dirty: NSRect) {
            guard let owner, let map = owner.map ?? last else { return }
            last = map
            for (h, hand) in owner.hands.enumerated() where hand.seen > 0.02 {
                guard let at = hand.at else { continue }
                let g = map.point(at.x, at.y), p = CGPoint(x: g.x - owner.corner.x, y: g.y - owner.corner.y)
                SlideCursors.paint(at: p, SlideCursors.colors[h], hand.doing, press: hand.press, alpha: hand.seen)
            }
        }
    }

    private static func paint(at p: CGPoint, _ c: NSColor, _ label: String, press: Double, alpha: Double) {
        guard let g = NSGraphicsContext.current?.cgContext else { return }
        g.saveGState()
        g.setAlpha(alpha)
        g.beginTransparencyLayer(auxiliaryInfo: nil)
        if press > 0 {
            let q = 34 * (1.2 - press)
            c.withAlphaComponent(0.35 * press).setFill()
            NSBezierPath(ovalIn: NSRect(x: p.x - q, y: p.y - q, width: 2 * q, height: 2 * q)).fill()
        }
        let a = NSBezierPath()
        a.move(to: p)
        for (x, y) in [(0.0, 21.0), (5.5, 16.0), (9.5, 24.5), (13.0, 23.0), (9.0, 14.5), (16.0, 14.0)] { a.line(to: CGPoint(x: p.x + x, y: p.y + y)) }
        a.close()
        a.lineJoinStyle = .round
        a.lineWidth = 3
        NSColor.white.setStroke()
        a.stroke()
        c.setFill()
        a.fill()
        if !label.isEmpty {
            let t = NSAttributedString(string: label, attributes: [.font: NSFont.systemFont(ofSize: 11, weight: .semibold), .foregroundColor: NSColor.white]), s = t.size()
            let b = NSRect(x: p.x + 15, y: p.y + 20, width: s.width + 14, height: s.height + 6)
            NSBezierPath(roundedRect: b, xRadius: 9, yRadius: 9).fill()
            t.draw(at: CGPoint(x: b.minX + 7, y: b.minY + 3))
        }
        g.endTransparencyLayer()
        g.restoreGState()
    }
}
