import AppKit
import ApplicationServices
import FreefallCore

/// Word through Apple events, by the document's name: never "the front document".
enum Word {
    static let id = "com.microsoft.Word"
    typealias Event = NSAppleEventDescriptor

    static func document(_ name: String) -> Event { PowerPoint.object("docu", "name", Event(string: name)) }
    private static func mark(_ name: String, _ part: Int) -> Event { PowerPoint.object("w110", "name", Event(string: "part\(part)"), of: document(name)) }
    private static func number(_ property: String, of object: Event) -> Int? {
        (try? PowerPoint.send("getd", PowerPoint.property(property, of: object), to: id))?.map { Int($0.int32Value) }
    }
    /// Where a part begins and ends, in letters from the start of the text.
    static func reach(_ name: String, _ part: Int) -> Range<Int>? {
        guard let a = number("1540", of: mark(name, part)), let b = number("1542", of: mark(name, part)), a < b else { return nil }
        return a..<b
    }
    static func length(_ name: String) -> Int? { number("1656", of: PowerPoint.property("wTxR", of: document(name))) }
    static func text(_ name: String) -> String? {
        (try? PowerPoint.send("getd", PowerPoint.property("1650", of: PowerPoint.property("wTxR", of: document(name))), to: id))??.stringValue
    }

    /// The place between two letters.
    private static func spot(_ name: String, _ at: Int) -> Event {
        var ends = [Int32(at).littleEndian, Int32(at).littleEndian]
        let where_ = Event(descriptorType: PowerPoint.code("iWrg"), bytes: &ends, length: 8) ?? .null()
        return PowerPoint.object("w122", "ID  ", where_, of: document(name))
    }
    static func insert(_ name: String, _ text: String, at: Int) throws {
        try PowerPoint.send("wITR", nil, [("5418", Event(string: text)), ("insh", spot(name, at))], suite: "sWRD", to: id)
    }
    static func insertFile(_ name: String, _ path: String, at: Int) throws {
        try PowerPoint.send("wiFl", nil, [("insh", spot(name, at)), ("5015", Event(string: path))], suite: "sWRD", to: id)
    }
    /// What Word knows of a place: 3 its page, 4 the pages of the document, 5 and 6 the points from the page's left and top.
    static func fact(_ name: String, _ at: Int, _ which: Int) -> Double? {
        let r = (try? PowerPoint.send("WgRi", spot(name, at), [("wIfT", Event(enumCode: 0x029A_0000 + OSType(which)))], suite: "sTXT", to: id)) ?? nil
        guard let r else { return nil }
        return r.stringValue.flatMap { Double($0) } ?? r.doubleValue
    }
    /// Its own window: where it is, and how many pages stand next to each other.
    static func arrange(_ name: String, frame: CGRect?, columns: Int, percent: Int) {
        let window = PowerPoint.property("1004", of: document(name)), zoom = PowerPoint.property("w255", of: PowerPoint.property("w254", of: window))
        let set = { (what: Event, value: Event) in _ = try? PowerPoint.send("setd", what, [("data", value)], to: id) }
        if let f = frame {
            let list = Event.list()
            for (k, v) in [f.minX, f.minY, f.maxX, f.maxY].enumerated() { list.insert(Event(int32: Int32(v)), at: k + 1) }
            set(PowerPoint.property("pbnd", of: window), list)
        }
        for (what, value) in [("3482", percent), ("3488", columns), ("3482", percent)] { set(PowerPoint.property(what, of: zoom), Event(int32: Int32(value))) }
    }
}

/// Where Word shows its pages: rows of pages next to each other, in the middle of the window.
struct PageGrid: Equatable {
    static let paper = CGSize(width: 612, height: 792), gap = 8.0
    var columns: Int, percent: Int, pages: Int
    var view: CGRect  // what is in sight
    var content: CGRect  // all pages, higher than the view when it scrolls

    /// All pages in sight, as large as they fit.
    static func fitting(_ pages: Int, in size: CGSize) -> (columns: Int, percent: Int) {
        let n = max(1, min(pages, 24))
        let best = (1...n).map { c -> (Int, Double) in
            let rows = Double((n + c - 1) / c)
            let across = (size.width - 30 - Double(c - 1) * 12) / (Double(c) * paper.width)
            return (c, min(across, (size.height - 16 - gap * (rows + 1)) / (rows * paper.height)))
        }.max { $0.1 < $1.1 } ?? (1, 1)
        return (best.0, max(20, min(100, Int(best.1 * 100))))
    }

    /// The point on the screen, or nil when that page is out of sight.
    func point(page: Int, x: Double, y: Double) -> CGPoint? {
        guard page >= 1, columns >= 1 else { return nil }
        let z = Double(percent) / 100, across = Double(min(columns, max(pages, page))), rows = Double((max(pages, page) + columns - 1) / columns)
        let between = max(Self.gap, 16 * z), w = Self.paper.width * z, h = Self.paper.height * z
        let left = view.midX - (across * w + (across - 1) * between) / 2
        let high = rows * h + (rows - 1) * Self.gap
        let top = content.height > view.height + 1 ? content.minY + Self.gap : view.midY - high / 2
        let column = Double((page - 1) % columns), row = Double((page - 1) / columns)
        let p = CGPoint(x: left + column * (w + between) + x * z, y: top + row * (h + Self.gap) + y * z)
        return view.contains(p) ? p : nil
    }
}

/// A long text typed in Word before the user's eyes (`pages.live`): several writers at
/// once, each in a part of its own, with a coloured cursor at its last word.
public final class LivePages: LiveWork {
    private struct Spot { var page: Int, x: Double, y: Double }
    private final class Page {
        let name: String
        var length: [Int: Int] = [:], total = 0, typed: [String] = [], touched = false  // only on `events`
        var pages: Int, now = 1, grid: PageGrid?, spots: [Int: Spot] = [:]  // on main: pages to make room for, and there now
        init(name: String, pages: Int) { (self.name, self.pages) = (name, pages) }
    }
    private var page: Page?

    public init() { super.init(.word) }
    override func forget() { page = nil }

    /// On the main thread; `reply` comes there too.
    public func run(_ m: PagesLive, reply: @escaping (SlidesResult) -> Void) {
        if m.op == "stop" { return stop() }
        run(m.query_id, m.op, reply) { [self] mine in
            switch m.op {
            case "open": (open(m, mine), nil)
            case "write", "equation": (write(m, mine), nil)
            case "rest": (rest(m, mine), nil)
            case "swap": swap(m, mine)
            default: ("unknown", nil)
            }
        }
    }

    // MARK: - Steps

    private func open(_ m: PagesLive, _ mine: Int) -> String? {
        guard let path = m.path, let name = m.name else { return "invalid" }
        if let error = open(path, name, mine) { return error }
        let page = Page(name: name, pages: max(1, m.pages ?? 1))
        guard let total = events.sync(execute: { Word.length(name) }) else { return "failed" }
        page.total = total
        guard ifAlive(mine, { self.page = page }) else { return "stopped" }
        work.async { [self] in track(page, mine) }
        return nil
    }

    private static func room(for window: CGRect) -> CGRect {
        let primary = NSScreen.screens.first?.frame.height ?? 0
        let visible = NSScreen.screens.map { s in CGRect(x: s.visibleFrame.minX, y: primary - s.visibleFrame.maxY, width: s.visibleFrame.width, height: s.visibleFrame.height) }
        return visible.first { $0.contains(CGPoint(x: window.midX, y: window.midY)) } ?? visible.first ?? window
    }

    /// Show all pages, and keep every cursor at its place on them.
    private func track(_ page: Page, _ mine: Int) {
        var area: (AXUIElement, AXUIElement)?, shown = 0, how = (columns: 0, percent: 0)
        while alive(mine) {
            if area == nil { area = Self.area(page.name) }
            guard let (view, content) = area.map({ (Office.frame($0.0), Office.frame($0.1)) }), view.width > 100, view.height > 100 else {
                area = nil
                DispatchQueue.main.async { [cursors] in cursors.map = nil }
                usleep(150_000)
                continue
            }
            let pages = DispatchQueue.main.sync { page.pages }
            if pages > shown {
                let first = shown == 0
                let room = first ? office.window(page.name).map { Self.room(for: Office.frame($0)) } : nil
                // The window grows first: its height decides how large the pages can be.
                let size = room.map { CGSize(width: $0.width, height: $0.height - max(120, view.minY - $0.minY) - 24) } ?? view.size
                how = PageGrid.fitting(pages, in: size)
                shown = pages
                events.sync { if typing(mine) { Word.arrange(page.name, frame: room, columns: how.columns, percent: how.percent) } }
                usleep(100_000)
                continue
            }
            let front = office.isFront(page.name)
            DispatchQueue.main.async { [self] in
                guard alive(mine) else { return }
                page.grid = PageGrid(columns: how.columns, percent: how.percent, pages: page.now, view: view, content: content)
                for h in page.spots.keys { place(h, page) }
                cursors.map = front ? SlideMap(corner: view.origin) : nil
            }
            usleep(120_000)
        }
    }

    /// What the window shows, and all of its pages.
    private static func area(_ name: String) -> (AXUIElement, AXUIElement)? {
        guard let window = Office.word.window(name) else { return nil }
        var found: (AXUIElement, AXUIElement)?
        func walk(_ e: AXUIElement, _ depth: Int) {
            guard found == nil, depth < 9 else { return }
            let role = Office.value(e, kAXRoleAttribute) as? String
            guard role != "AXToolbar", role != "AXTabGroup" else { return }
            for c in Office.value(e, kAXChildrenAttribute) as? [AXUIElement] ?? [] {
                if role == "AXScrollArea", Office.value(c, kAXRoleAttribute) as? String == "AXLayoutArea" { found = (e, c); return }
                walk(c, depth + 1)
            }
        }
        walk(window, 0)
        return found
    }

    /// On main: the cursor goes to the last word of its part.
    private func place(_ h: Int, _ page: Page, doing: String? = nil) {
        guard let grid = page.grid, let s = page.spots[h] else { return }
        guard let p = grid.point(page: s.page, x: s.x, y: s.y) else { return cursors.leave(h) }
        let z = Double(grid.percent) / 100
        let to = SlidesPlace(x: p.x - grid.view.minX + 2, y: p.y - grid.view.minY + 9 * z, w: 0, h: 0, helper: h)
        cursors.go(h, to: to, doing: doing ?? cursors.hands[h].doing)
    }

    private func write(_ m: PagesLive, _ mine: Int) -> String? {
        guard let page = locked({ page }), let part = m.spot, let h = m.helper, SlideCursors.colors.indices.contains(h) else { return "no_page" }
        guard m.op == "write" ? m.text?.isEmpty == false : m.path != nil else { return "invalid" }
        var spot: Spot?, pages = 0
        let error = events.sync { () -> String? in
            guard typing(mine) else { return "stopped" }
            guard let now = Word.reach(page.name, part) else { return "no_part" }
            if now.count != page.length[part] ?? 1 { page.touched = true }  // the user typed there
            let at = now.upperBound - 1  // in front of the mark, so the part grows
            do {
                if let text = m.text, m.op == "write" {
                    try Word.insert(page.name, text.replacingOccurrences(of: "\n", with: "\r"), at: at)
                    page.typed += text.split(separator: "\n").map(String.init)
                } else {
                    try Word.insertFile(page.name, m.path!, at: at)
                }
            } catch { return "failed" }
            guard let end = Word.reach(page.name, part) else { return "no_part" }
            page.length[part] = end.count
            let last = max(end.lowerBound, end.upperBound - 1)
            if let n = Word.fact(page.name, last, 3), let x = Word.fact(page.name, last, 5), let y = Word.fact(page.name, last, 6), n >= 1 { spot = Spot(page: Int(n), x: x, y: y) }
            pages = Int(Word.fact(page.name, last, 4) ?? 0)
            return nil
        }
        DispatchQueue.main.async { [self] in
            guard typing(mine) else { return }
            if pages > 0 { page.now = pages }
            page.pages = max(page.pages, min(pages, 200))
            if let spot { page.spots[h] = spot }
            place(h, page, doing: "Writing")
            if m.op == "equation" { cursors.press(h) }
        }
        return error
    }

    private func rest(_ m: PagesLive, _ mine: Int) -> String? {
        guard locked({ page }) != nil, let h = m.helper else { return "no_page" }
        DispatchQueue.main.async { [self] in if typing(mine) { cursors.rest(h) } }
        return nil
    }

    private func swap(_ m: PagesLive, _ mine: Int) -> (String?, Bool?) {
        guard let page = locked({ page }), let path = m.path, let name = m.name, name != page.name else { return ("no_page", nil) }
        return swap(path, name, for: page.name, mine) {
            let typed = page.length.values.map { $0 - 1 }.reduce(0, +)
            guard !page.touched, Word.length(page.name) == page.total + typed, let all = Word.text(page.name) else { return false }
            return page.typed.allSatisfy { all.contains($0) }
        }
    }
}
