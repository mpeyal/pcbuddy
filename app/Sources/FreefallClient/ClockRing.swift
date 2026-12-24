import AppKit
import ApplicationServices

/// A timer or an alarm that rings (personal build). The sound does not belong to Clock's
/// window but to its notification, and goes on until "Stop" is chosen there.
enum ClockRing {
    enum Kind: Equatable { case timer, alarm }
    struct Ring { let element: AXUIElement, kind: Kind, stop: String }

    /// What a notification is, from its description ("Clock, Timer") and the names of its actions.
    /// A timer offers to repeat, an alarm to snooze.
    static func kind(_ description: String, _ actions: [String]) -> Kind? {
        guard description.hasPrefix("Clock,"), action("Stop", in: actions) != nil else { return nil }
        return action("Repeat", in: actions) != nil ? .timer : .alarm
    }
    /// Its own actions have names of several lines: "Name:Stop", "Target:0x0", "Selector:(null)".
    static func action(_ name: String, in actions: [String]) -> String? {
        actions.first { $0 == "Name:\(name)" || $0.hasPrefix("Name:\(name)\n") }
    }

    static func ringing(_ app: AXUIElement) -> [Ring] {
        var found: [Ring] = []
        func go(_ e: AXUIElement, _ depth: Int) {
            guard depth < 14 else { return }
            if (value(e, kAXSubroleAttribute) as? String)?.hasPrefix("AXNotificationCenter") == true {
                var names: CFArray?
                AXUIElementCopyActionNames(e, &names)
                let actions = names as? [String] ?? []
                if let kind = kind(value(e, kAXDescriptionAttribute) as? String ?? "", actions), let stop = action("Stop", in: actions) {
                    found.append(Ring(element: e, kind: kind, stop: stop))
                }
                return
            }
            for c in value(e, kAXChildrenAttribute) as? [AXUIElement] ?? [] { go(c, depth + 1) }
        }
        for w in value(app, kAXWindowsAttribute) as? [AXUIElement] ?? [] { go(w, 0) }
        return found
    }

    /// Stops what rings now; several lie on one another. False: nothing of this kind rang.
    @discardableResult static func stop(_ kind: Kind? = nil) -> Bool {
        guard let app = center() else { return false }
        var any = false
        for _ in 0..<8 {
            guard let ring = ringing(app).first(where: { kind == nil || $0.kind == kind }),
                  AXUIElementPerformAction(ring.element, ring.stop as CFString) == .success else { break }
            any = true
            lock.withLock { last = Date() }
            usleep(500_000)  // it slides away, and the next one comes up
        }
        return any
    }

    private static let lock = NSLock()
    nonisolated(unsafe) private static var last = Date.distantPast
    /// Something was made silent moments ago.
    static var justStopped: Bool { lock.withLock { Date().timeIntervalSince(last) < 10 } }

    static func center() -> AXUIElement? {
        guard let app = NSRunningApplication.runningApplications(withBundleIdentifier: "com.apple.notificationcenterui").first else { return nil }
        let element = AXUIElementCreateApplication(app.processIdentifier)
        AXUIElementSetMessagingTimeout(element, 2)
        return element
    }
    private static func value(_ e: AXUIElement, _ key: String) -> AnyObject? {
        var v: AnyObject?
        return AXUIElementCopyAttributeValue(e, key as CFString, &v) == .success ? v : nil
    }
}

/// Ends every timer that rings after two seconds, also one that was not started by voice.
/// Alarms ring until someone stops them: they may have to wake somebody.
public final class TimerSilencer: @unchecked Sendable {
    static let seconds = 2.0
    private let queue = DispatchQueue(label: "freefall.timer.silencer", qos: .utility)
    private var ticks: DispatchSourceTimer?, app: AXUIElement?, since: Date?, failed = 0

    public init() {}

    public func start() {
        queue.async { [self] in
            guard ticks == nil else { return }
            let t = DispatchSource.makeTimerSource(queue: queue)
            t.schedule(deadline: .now() + 1, repeating: 0.5, leeway: .milliseconds(100))
            t.setEventHandler { [weak self] in self?.look() }
            t.resume()
            ticks = t
        }
    }
    public func stop() { queue.async { [self] in ticks?.cancel(); ticks = nil } }

    /// A look comes every half second: the one nearest to two seconds after the first.
    static func isDue(since: Date, now: Date) -> Bool { now.timeIntervalSince(since) > seconds - 0.3 }

    private func look() {
        guard AXIsProcessTrusted() else { return }
        if app == nil { app = ClockRing.center() }
        guard let app else { return }
        // Without a notification there is no window, and this is all that is asked.
        var windows: AnyObject?
        guard AXUIElementCopyAttributeValue(app, kAXWindowsAttribute as CFString, &windows) == .success else {
            since = nil
            failed += 1
            if failed > 10 { (self.app, failed) = (nil, 0) }  // it was started anew
            return
        }
        failed = 0
        guard let list = windows as? [AXUIElement], !list.isEmpty, ClockRing.ringing(app).contains(where: { $0.kind == .timer }) else { since = nil; return }
        guard let first = since else { since = Date(); return }
        if Self.isDue(since: first, now: Date()) {
            ClockRing.stop(.timer)
            since = nil
        }
    }
}
