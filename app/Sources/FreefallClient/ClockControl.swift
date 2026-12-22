import AppKit
import ApplicationServices
import FreefallCore

/// Alarms, timers and the stopwatch in Apple's Clock, through the names its
/// buttons give to Accessibility (personal build): no pointer, no guessing
/// where a field is. Every step is checked on the screen's own state. Returns
/// an error or nil; `clock_failed` and `clock_busy` are taken over by the model.
struct ClockControl {
    /// Behind the lock screen no app shows a window: say so at once.
    static var locked: Bool {
        (CGSessionCopyCurrentDictionary() as? [String: Any])?["CGSSessionScreenIsLocked"] as? Bool == true
    }

    static func run(_ action: ClockAction) -> String? {
        if locked { return "screen_locked" }
        guard let clock = ClockControl() else { return "clock_failed" }
        // A form the user has open is theirs.
        if clock.first("AXDateTimeArea") != nil { return "clock_busy" }
        switch action {
        case .stopwatch(let what): return clock.stopwatch(what)
        case .timer(let h, let m, let s): return clock.startTimer([h, m, s])
        case .timerPause: return clock.pressTimer("Pause", then: "Resume")
        case .timerResume: return clock.pressTimer("Resume", then: "Pause")
        case .timerCancel: return clock.pressTimer("Cancel", then: nil)
        case .alarm(let t): return clock.setAlarm(t)
        case .alarmSwitch(let which, let on): return clock.switchAlarm(which, on: on)
        case .alarmDelete(let which): return clock.deleteAlarm(which)
        }
    }

    // MARK: - Clock's window

    private let pid: pid_t
    private let window: AXUIElement

    private init?() {
        let id = "com.apple.clock"
        guard let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: id) else { return nil }
        let cfg = NSWorkspace.OpenConfiguration()
        cfg.activates = true
        NSWorkspace.shared.openApplication(at: url, configuration: cfg) { _, _ in }
        var found: (pid_t, AXUIElement)?
        _ = Self.wait(8) {
            guard let app = NSRunningApplication.runningApplications(withBundleIdentifier: id).first else { return false }
            let element = AXUIElementCreateApplication(app.processIdentifier)
            guard let w = (Self.value(element, kAXWindowsAttribute) as? [AXUIElement])?.first else { return false }
            if Self.value(w, kAXMinimizedAttribute) as? Bool == true { AXUIElementSetAttributeValue(w, kAXMinimizedAttribute as CFString, kCFBooleanFalse) }
            guard Self.all(w).contains(where: { Self.role($0) == "AXRadioButton" && Self.name($0) == "Alarms" }) else { return false }
            found = (app.processIdentifier, w)
            return true
        }
        guard let found else { return nil }
        (pid, window) = found
    }

    private static func value(_ e: AXUIElement, _ key: String) -> AnyObject? {
        var v: AnyObject?
        return AXUIElementCopyAttributeValue(e, key as CFString, &v) == .success ? v : nil
    }
    private static func role(_ e: AXUIElement) -> String { value(e, kAXRoleAttribute) as? String ?? "" }
    private static func name(_ e: AXUIElement) -> String {
        for k in [kAXTitleAttribute, kAXDescriptionAttribute] { if let s = value(e, k) as? String, !s.isEmpty { return s } }
        return ""
    }
    private static func all(_ e: AXUIElement, depth: Int = 0) -> [AXUIElement] {
        guard depth < 18 else { return [e] }
        return [e] + (value(e, kAXChildrenAttribute) as? [AXUIElement] ?? []).flatMap { all($0, depth: depth + 1) }
    }
    private static func wait(_ seconds: Double, _ test: () -> Bool) -> Bool {
        let end = Date().addingTimeInterval(seconds)
        while true {
            if test() { return true }
            if Date() > end { return false }
            usleep(30_000)
        }
    }

    private func first(_ role: String, _ name: String? = nil, enabled: Bool = false) -> AXUIElement? {
        Self.all(window).first {
            Self.role($0) == role && (name == nil || Self.name($0) == name) && (!enabled || Self.value($0, kAXEnabledAttribute) as? Bool != false)
        }
    }
    private func button(_ name: String) -> AXUIElement? { first("AXButton", name, enabled: true) }
    @discardableResult private func press(_ e: AXUIElement) -> Bool { AXUIElementPerformAction(e, kAXPressAction as CFString) == .success }

    /// Shows a page and waits for something that is only on it.
    private func page(_ name: String, _ ready: () -> Bool) -> Bool {
        guard let tab = first("AXRadioButton", name) else { return false }
        if (Self.value(tab, kAXValueAttribute) as? NSNumber)?.intValue != 1 { press(tab) }
        return Self.wait(3, ready)
    }

    // MARK: - Stopwatch

    private func stopwatch(_ what: ClockAction.Stopwatch) -> String? {
        // "Lap" is only here, switched off at zero; stopped, "Reset" is in its place.
        guard page("Stopwatch", { first("AXButton", "Lap") != nil || first("AXButton", "Reset") != nil }) else { return "clock_failed" }
        switch what {
        case .start:
            if button("Stop") != nil { return nil }
            guard let b = button("Start"), press(b), Self.wait(2, { button("Stop") != nil }) else { return "clock_failed" }
        case .stop:
            guard let b = button("Stop") else { return "no_stopwatch" }
            guard press(b), Self.wait(2, { button("Start") != nil }) else { return "clock_failed" }
        case .reset:
            if let b = button("Stop") { press(b); _ = Self.wait(2) { button("Reset") != nil } }
            guard let b = button("Reset") else { return nil }  // at zero already
            guard press(b), Self.wait(2, { button("Reset") == nil }) else { return "clock_failed" }
        case .lap:
            guard button("Stop") != nil, let b = button("Lap") else { return "no_stopwatch" }
            guard press(b) else { return "clock_failed" }
        }
        return nil
    }

    // MARK: - Timer

    private func startTimer(_ parts: [Int]) -> String? {
        func wheels() -> [AXUIElement] { Self.all(window).filter { Self.role($0) == "AXSlider" } }
        guard page("Timers", { wheels().count == 3 || button("Pause") != nil || button("Resume") != nil }) else { return "clock_failed" }
        guard wheels().count == 3 else { return "clock_busy" }  // one is running: the form is elsewhere
        for (i, wanted) in parts.enumerated() {
            func shown() -> Int? { wheels().dropFirst(i).first.flatMap { Self.value($0, kAXValueAttribute) as? String }.flatMap { Int($0.prefix { $0.isNumber }) } }
            for _ in 0..<3 where shown() != wanted {
                guard let wheel = wheels().dropFirst(i).first else { return "clock_failed" }
                press(wheel)
                type(String(wanted))
                _ = Self.wait(0.8) { shown() == wanted }
            }
            guard shown() == wanted else { return "clock_failed" }
        }
        guard let b = button("Start"), press(b), Self.wait(2, { button("Pause") != nil }) else { return "clock_failed" }
        return nil
    }

    private func pressTimer(_ name: String, then next: String?) -> String? {
        guard page("Timers", { first("AXButton", "Cancel") != nil }) else { return "clock_failed" }
        guard let b = button(name) else { return "no_timer" }
        let before = Self.all(window).filter { Self.role($0) == "AXButton" && Self.name($0) == name }.count
        guard press(b), Self.wait(2, {
            if let next { return button(next) != nil }
            return Self.all(window).filter { Self.role($0) == "AXButton" && Self.name($0) == name && Self.value($0, kAXEnabledAttribute) as? Bool != false }.count < before
        }) else { return "clock_failed" }
        return nil
    }

    /// Digits, to Clock only.
    private func type(_ digits: String) {
        let keys: [Character: CGKeyCode] = ["0": 29, "1": 18, "2": 19, "3": 20, "4": 21, "5": 23, "6": 22, "7": 26, "8": 28, "9": 25]
        for c in digits {
            guard let key = keys[c] else { continue }
            for down in [true, false] {
                guard let e = CGEvent(keyboardEventSource: nil, virtualKey: key, keyDown: down) else { continue }
                var u = Array(String(c).utf16)
                e.keyboardSetUnicodeString(stringLength: u.count, unicodeString: &u)
                e.flags = []
                e.setIntegerValueField(.eventSourceUserData, value: Freefall.eventTag)
                e.postToPid(pid)
                usleep(15_000)
            }
        }
    }

    // MARK: - Alarms

    private struct Card { let element: AXUIElement; let time: ClockAction.Time; let toggle: AXUIElement?; let on: Bool }

    private func cards() -> [Card] {
        Self.all(window).compactMap { e in
            guard Self.role(e) == "AXButton", (Self.value(e, kAXIdentifierAttribute) as? String)?.hasPrefix("Alarm-") == true,
                  let time = ClockAction.Time(card: Self.name(e)) else { return nil }
            let toggle = Self.all(e).first { Self.role($0) == "AXCheckBox" }
            return Card(element: e, time: time, toggle: toggle, on: (toggle.flatMap { Self.value($0, kAXValueAttribute) } as? NSNumber)?.intValue == 1)
        }
    }
    private func alarmsPage() -> Bool {
        guard page("Alarms", { first("AXMenuButton") != nil && first("AXSlider") == nil && first("AXButton", "Lap") == nil && first("AXButton", "Reset") == nil }) else { return false }
        _ = Self.wait(0.4) { !cards().isEmpty }  // the cards come a moment after the page
        return true
    }

    private func setAlarm(_ t: ClockAction.Time) -> String? {
        guard alarmsPage() else { return "clock_failed" }
        if let old = cards().first(where: { $0.time == t }) { return set(old, on: true) }
        guard let add = first("AXMenuButton"), press(add), Self.wait(3, { first("AXDateTimeArea") != nil }), let field = first("AXDateTimeArea") else { return "clock_failed" }
        let calendar = Calendar.current
        guard let date = calendar.date(from: DateComponents(year: 2000, month: 1, day: 1, hour: t.hour, minute: t.minute)) else { return "clock_failed" }
        AXUIElementSetAttributeValue(field, kAXValueAttribute as CFString, date as CFDate)
        guard let shown = Self.value(field, kAXValueAttribute) as? Date, calendar.component(.hour, from: shown) == t.hour, calendar.component(.minute, from: shown) == t.minute,
              let save = button("Save"), press(save), Self.wait(3, { cards().contains { $0.time == t && $0.on } }) else {
            if let cancel = button("Cancel") { press(cancel) }
            return "clock_failed"
        }
        return nil
    }

    private func set(_ card: Card, on: Bool) -> String? {
        if card.on == on { return nil }
        guard let toggle = card.toggle, press(toggle) else { return "clock_failed" }
        return Self.wait(2, { cards().contains { $0.time == card.time && $0.on == on } }) ? nil : "clock_failed"
    }

    private func pick(_ which: ClockAction.Which, _ cards: [Card]) -> [Card] {
        switch which {
        case .all, .only: return cards
        case .at(let t): return cards.filter { $0.time == t }
        case .near(let t): return cards.filter { $0.time.minute == t.minute && $0.time.hour % 12 == t.hour % 12 }
        }
    }

    private func switchAlarm(_ which: ClockAction.Which, on: Bool) -> String? {
        guard alarmsPage() else { return "clock_failed" }
        let named = pick(which, cards()), change = named.filter { $0.on != on }
        if named.isEmpty { return "no_alarm" }
        if which != .all, change.count > 1 { return "which_alarm" }
        for card in change { if let error = set(card, on: on) { return error } }
        return nil
    }

    private func deleteAlarm(_ which: ClockAction.Which) -> String? {
        guard which != .all, alarmsPage() else { return "clock_failed" }
        let before = cards(), named = pick(which, before)
        guard let card = named.first else { return "no_alarm" }
        guard named.count == 1 else { return "which_alarm" }
        guard press(card.element), Self.wait(3, { button("Delete") != nil }), let b = button("Delete"), press(b) else { return "clock_failed" }
        return Self.wait(3, { first("AXDateTimeArea") == nil && cards().count < before.count }) ? nil : "clock_failed"
    }
}
