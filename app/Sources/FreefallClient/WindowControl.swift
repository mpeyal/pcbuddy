import AppKit
import ApplicationServices
import FreefallCore

/// Windows without the pointer (personal build): minimize, maximize, full
/// screen, halves, hide, close. Through Accessibility, and each checked on the
/// window itself. Returns an error or nil; `window_failed` goes to the model.
enum WindowControl {
    /// What was put away last: "bring it back" names no app.
    nonisolated(unsafe) private static var last: NSRunningApplication?

    /// The open apps a user sees, without this one.
    static var open: [NSRunningApplication] {
        NSWorkspace.shared.runningApplications.filter { $0.activationPolicy == .regular && !$0.isTerminated && $0 != .current }
    }

    static func app(_ name: String) -> NSRunningApplication? {
        let apps = open
        return SystemAction.openApp(name, in: apps.map { $0.localizedName ?? "" }).map { apps[$0] }
    }

    /// An app that shows only in the menu bar, by the name of the app in Applications it belongs
    /// to ("OneDrive" for the helper inside it). Never a part of macOS.
    static func menuBarApp(_ name: String) -> NSRunningApplication? {
        func owner(_ a: NSRunningApplication) -> String? {
            guard let path = a.bundleURL?.path, let r = path.range(of: #"^(/Applications|/Users/[^/]+/Applications)/([^/]+/)?[^/]+\.app"#, options: .regularExpression) else { return nil }
            return String(path[r])
        }
        let all = NSWorkspace.shared.runningApplications.filter { a in
            a.activationPolicy == .accessory && !a.isTerminated && a != .current && !(a.bundleIdentifier ?? "").hasPrefix("com.apple.") && owner(a) != nil
        }
        let owners = Array(Set(all.compactMap(owner))).sorted()
        guard let i = SystemAction.openApp(name, in: owners.map { (($0 as NSString).lastPathComponent as NSString).deletingPathExtension }) else { return nil }
        let mine = all.filter { owner($0) == owners[i] }
        return mine.first { $0.bundleURL?.path == owners[i] } ?? mine.first
    }

    static func run(_ what: SystemAction.WindowAction, app name: String?) -> String? {
        if ClockControl.locked { return "screen_locked" }
        if what == .desktop {
            for a in open where !a.isHidden { putAway(a) }
            return nil
        }
        let chosen: NSRunningApplication?
        if let name { chosen = app(name) } else if what == .restore, let last, !last.isTerminated { chosen = last } else {
            chosen = NSWorkspace.shared.frontmostApplication.flatMap { $0 == .current ? nil : $0 }
        }
        guard let app = chosen else { return name == nil ? "no_window" : "not_running" }
        if what == .hide {
            last = app
            putAway(app)
            return wait(1.5) { app.isHidden } ? nil : "window_failed"
        }
        if app.isHidden { app.unhide() }
        let element = AXUIElementCreateApplication(app.processIdentifier)
        AXUIElementSetMessagingTimeout(element, 2)
        let all = (value(element, kAXWindowsAttribute) as? [AXUIElement] ?? []).filter { value($0, kAXRoleAttribute) as? String == "AXWindow" }
        let small = all.filter { value($0, kAXMinimizedAttribute) as? Bool == true }
        if what == .restore {
            for w in small { set(w, kAXMinimizedAttribute, kCFBooleanFalse) }
            app.activate()
            return all.isEmpty ? "no_window" : nil
        }
        let front = [kAXFocusedWindowAttribute, kAXMainWindowAttribute].lazy.compactMap { value(element, $0) }.map { $0 as! AXUIElement }
            .first { value($0, kAXRoleAttribute) as? String == "AXWindow" }
        guard let w = front ?? all.first(where: { w in !small.contains { CFEqual($0, w) } }) ?? all.first else { return "no_window" }
        switch what {
        case .minimize:
            last = app
            if full(w) { leaveFull(w) }
            set(w, kAXMinimizedAttribute, kCFBooleanTrue)
            return wait(1.5) { value(w, kAXMinimizedAttribute) as? Bool == true } ? nil : "window_failed"
        case .fullscreen, .unfullscreen:
            let on = what == .fullscreen
            show(w, of: app)
            if full(w) == on { return nil }
            set(w, "AXFullScreen", on ? kCFBooleanTrue : kCFBooleanFalse)
            return wait(2.5) { full(w) == on } ? nil : "window_failed"
        case .maximize, .left, .right:
            show(w, of: app)
            if full(w) {
                if what == .maximize { return nil }
                leaveFull(w)
            }
            return place(w, what)
        case .close, .closeall:
            let these = what == .close ? [w] : all
            for one in these {
                guard let b = value(one, kAXCloseButtonAttribute) else { return "window_failed" }
                AXUIElementPerformAction(b as! AXUIElement, kAXPressAction as CFString)
            }
            // Gone, or its app asks about unsaved work.
            let gone = wait(2) {
                let now = value(element, kAXWindowsAttribute) as? [AXUIElement] ?? []
                return !these.contains { t in now.contains { CFEqual($0, t) } }
            }
            if !gone { app.activate() }
            return gone ? nil : "still_open"
        case .restore, .hide, .desktop: return nil
        }
    }

    /// `hide()` alone is refused to an app that is not in front (macOS 26).
    private static func putAway(_ app: NSRunningApplication) {
        let e = AXUIElementCreateApplication(app.processIdentifier)
        AXUIElementSetMessagingTimeout(e, 1)
        if AXUIElementSetAttributeValue(e, kAXHiddenAttribute as CFString, kCFBooleanTrue) != .success { app.hide() }
    }

    // MARK: - One window

    private static func show(_ w: AXUIElement, of app: NSRunningApplication) {
        if value(w, kAXMinimizedAttribute) as? Bool == true { set(w, kAXMinimizedAttribute, kCFBooleanFalse) }
        AXUIElementPerformAction(w, kAXRaiseAction as CFString)
        app.activate()
    }

    private static func full(_ w: AXUIElement) -> Bool { value(w, "AXFullScreen") as? Bool == true }

    private static func leaveFull(_ w: AXUIElement) {
        set(w, "AXFullScreen", kCFBooleanFalse)
        _ = wait(2.5) { !full(w) }
        usleep(700_000)  // the slide back to the desktop
    }

    /// `visible` (Cocoa, from the bottom) as a window frame (from the top of the first screen).
    static func target(_ what: SystemAction.WindowAction, visible: CGRect, primaryHeight: CGFloat) -> CGRect {
        var r = CGRect(x: visible.minX, y: primaryHeight - visible.maxY, width: visible.width, height: visible.height)
        if what == .left || what == .right {
            r.size.width = (r.width / 2).rounded(.down)
            if what == .right { r.origin.x = visible.maxX - r.width }
        }
        return r
    }

    private static func frame(_ w: AXUIElement) -> CGRect? {
        var p = CGPoint.zero, s = CGSize.zero
        guard let a = value(w, kAXPositionAttribute), let b = value(w, kAXSizeAttribute),
              AXValueGetValue(a as! AXValue, .cgPoint, &p), AXValueGetValue(b as! AXValue, .cgSize, &s) else { return nil }
        return CGRect(origin: p, size: s)
    }

    private static func place(_ w: AXUIElement, _ what: SystemAction.WindowAction) -> String? {
        guard let before = frame(w), let first = NSScreen.screens.first else { return "window_failed" }
        let middle = CGPoint(x: before.midX, y: first.frame.height - before.midY)
        let screen = NSScreen.screens.first { $0.frame.contains(middle) } ?? first
        var to = target(what, visible: screen.visibleFrame, primaryHeight: first.frame.height)
        for _ in 0..<2 {  // the first size may be held back by the old position
            if let p = AXValueCreate(.cgPoint, &to.origin) { set(w, kAXPositionAttribute, p) }
            if let s = AXValueCreate(.cgSize, &to.size) { set(w, kAXSizeAttribute, s) }
        }
        // An app may keep to its own steps or a smallest width: near enough is done.
        let done = wait(1) {
            guard let f = frame(w) else { return false }
            return abs(f.minY - to.minY) < 60 && abs(f.minX - to.minX) < 60 && f.width > to.width * 0.85 && f.height > to.height * 0.85
        }
        return done ? nil : "window_failed"
    }

    private static func value(_ e: AXUIElement, _ key: String) -> AnyObject? {
        var v: AnyObject?
        return AXUIElementCopyAttributeValue(e, key as CFString, &v) == .success ? v : nil
    }
    private static func set(_ e: AXUIElement, _ key: String, _ v: CFTypeRef) { AXUIElementSetAttributeValue(e, key as CFString, v) }
    private static func wait(_ seconds: Double, _ test: () -> Bool) -> Bool {
        let end = Date().addingTimeInterval(seconds)
        while true {
            if test() { return true }
            if Date() > end { return false }
            usleep(30_000)
        }
    }
}
