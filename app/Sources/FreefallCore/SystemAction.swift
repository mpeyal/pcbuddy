import Foundation

/// `open "system dark mode"`: things about the Mac itself that are slow or
/// impossible to reach by clicking (personal build). Pure: only the meaning of
/// the words; the client carries it out (FreefallClient/SystemControl.swift).
/// The brain's gate asks the user before those in `asks` (safety/gate.py).
public enum SystemAction: Equatable, Sendable {
    case settings(pane: String)
    case dark(Bool)
    case wifi(Bool)
    case wallpaper(String)
    case sleep, restart, shutDown
    case volume(Level), brightness(Level)
    case mute(Bool)
    case clock(ClockAction)
    case quit(app: String)
    /// Every open app but Finder and Terminal.
    case quitAll
    /// From a setup file; nil: the newest one.
    case install(String?)
    /// Closes the disks of opened setup files; nil: all of them.
    case eject(String?)
    case dockAdd(app: String), dockRemove(app: String)
    case window(WindowAction, app: String?)

    public var appName: String? {
        switch self {
        case .quit(let app), .dockAdd(let app): return app
        case .window(_, let app): return app
        default: return nil
        }
    }

    /// `closeall`: every window of the app; `desktop`: every app is hidden.
    public enum WindowAction: String, Sendable, CaseIterable {
        case minimize, maximize, fullscreen, unfullscreen, restore, hide, left, right, close, closeall, desktop
    }

    /// Percent: to a value, or by a difference.
    public enum Level: Equatable, Sendable {
        case to(Int), by(Int)

        /// "40", "up", "down 20"; nil for anything else.
        static func parse(_ words: [String]) -> Level? {
            func percent(_ s: String) -> Int? {
                guard let n = Int(s), s.allSatisfy(\.isASCII), (0...100).contains(n), !s.hasPrefix("+"), !s.hasPrefix("-") else { return nil }
                return n
            }
            guard let first = words.first, words.count <= 2 else { return nil }
            if first == "up" || first == "down" {
                guard let step = words.count == 2 ? percent(words[1]) : 12 else { return nil }  // 12: two presses of the key
                return .by(first == "up" ? step : -step)
            }
            return words.count == 1 ? percent(first).map { .to($0) } : nil
        }

        public func applied(to now: Double, floor: Double = 0) -> Double {
            switch self {
            case .to(let n): return min(1, max(floor, Double(n) / 100))
            case .by(let n): return min(1, max(floor, now + Double(n) / 100))
            }
        }
    }

    /// Which of the open apps `said` means: its whole name, else the one name
    /// it is a part of ("Word" is Microsoft Word, "Chrome" is Google Chrome).
    /// Nil for none and for more than one.
    public static func openApp(_ said: String, in names: [String]) -> Int? {
        func words(_ s: String) -> [String] { s.lowercased().split { !$0.isLetter && !$0.isNumber }.map(String.init) }
        let want = words(said)
        guard !want.isEmpty else { return nil }
        if let i = names.firstIndex(where: { words($0) == want }) { return i }
        if let i = names.firstIndex(where: { words($0).joined() == want.joined() }) { return i }  // "Power Point"
        let part = names.indices.filter { i in
            let have = words(names[i])
            return want.allSatisfy(have.contains) || have.joined().hasSuffix(want.joined())
        }
        return part.count == 1 ? part[0] : nil
    }

    /// Pages of System Settings by the names people use.
    public static let panes: [String: String] = [
        "wallpaper": "com.apple.Wallpaper-Settings.extension", "background": "com.apple.Wallpaper-Settings.extension",
        "appearance": "com.apple.Appearance-Settings.extension", "theme": "com.apple.Appearance-Settings.extension",
        "wifi": "com.apple.wifi-settings-extension", "bluetooth": "com.apple.BluetoothSettings",
        "network": "com.apple.Network-Settings.extension", "sound": "com.apple.Sound-Settings.extension",
        "display": "com.apple.Displays-Settings.extension", "displays": "com.apple.Displays-Settings.extension",
        "battery": "com.apple.Battery-Settings.extension", "keyboard": "com.apple.Keyboard-Settings.extension",
        "mouse": "com.apple.Mouse-Settings.extension", "trackpad": "com.apple.Trackpad-Settings.extension",
        "notifications": "com.apple.Notifications-Settings.extension", "notification": "com.apple.Notifications-Settings.extension",
        "focus": "com.apple.Focus-Settings.extension", "lock screen": "com.apple.Lock-Screen-Settings.extension",
        "desktop": "com.apple.Desktop-Settings.extension", "dock": "com.apple.Desktop-Settings.extension",
    ]

    /// Nil: does not start with "system ". `.some(nil)`: it does, but nothing here has that name.
    public static func parse(_ name: String) -> SystemAction?? {
        let words = name.split(whereSeparator: \.isWhitespace).map(String.init)
        guard words.first?.lowercased() == "system", words.count > 1 else { return nil }
        let rest = words.dropFirst().joined(separator: " "), low = rest.lowercased()
        switch low {
        case "settings", "preferences", "information": return nil  // the apps of that name
        case "dark mode": return .dark(true)
        case "light mode": return .dark(false)
        case "wifi on": return .wifi(true)
        case "wifi off": return .wifi(false)
        case "sleep": return .sleep
        case "restart": return .restart
        case "shut down": return .shutDown
        case "mute": return .mute(true)
        case "unmute": return .mute(false)
        case "quit all": return .quitAll
        case "install": return .install(nil)
        case "eject all": return .eject(nil)
        default: break
        }
        if low.hasSuffix(" settings") { return .some(panes[String(low.dropLast(9))].map { .settings(pane: $0) }) }
        if low.hasPrefix("window ") {
            let parts = rest.split(separator: " ", maxSplits: 2).map(String.init)
            guard parts.count > 1, let what = WindowAction(rawValue: parts[1].lowercased()) else { return .some(nil) }
            return .window(what, app: parts.count > 2 ? parts[2] : nil)
        }
        if low.hasPrefix("eject ") { return .eject(String(rest.dropFirst(6))) }
        if low.hasPrefix("install ") { return .install(String(rest.dropFirst(8))) }
        if low.hasPrefix("dock add ") { return .dockAdd(app: String(rest.dropFirst(9))) }
        if low.hasPrefix("dock remove ") { return .dockRemove(app: String(rest.dropFirst(12))) }
        if low.hasPrefix("quit ") { return .quit(app: String(rest.dropFirst(5))) }
        if low.hasPrefix("wallpaper ") { return .wallpaper(String(rest.dropFirst(10))) }
        let parts = low.split(separator: " ").map(String.init)
        if ["alarm", "timer", "stopwatch", "worldclock", "ring"].contains(parts[0]) { return .some(ClockAction.parse(parts).map { .clock($0) }) }
        if parts[0] == "volume" { return .some(Level.parse(Array(parts.dropFirst())).map { .volume($0) }) }
        if parts[0] == "brightness" { return .some(Level.parse(Array(parts.dropFirst())).map { .brightness($0) }) }
        return .some(nil)
    }
}

/// `alarm 07:30`, `alarm 07:30 off`, `alarm all off`, `alarm delete`, `timer 0:10:00`
/// (hours, minutes, seconds), `timer pause`, `stopwatch start`, `alarm show`, `ring stop`; see src/freefall/clock_words.py.
public enum ClockAction: Equatable, Sendable {
    public enum Stopwatch: String, Sendable { case start, stop, reset, lap }

    public struct Time: Equatable, Sendable {
        public let hour: Int, minute: Int
        public init?(hour: Int, minute: Int) {
            guard (0..<24).contains(hour), (0..<60).contains(minute) else { return nil }
            (self.hour, self.minute) = (hour, minute)
        }
        /// "07:30".
        init?(_ s: String) {
            let p = s.split(separator: ":", omittingEmptySubsequences: false)
            guard p.count == 2, (1...2).contains(p[0].count), p[1].count == 2, let h = ClockAction.number(p[0]), let m = ClockAction.number(p[1]) else { return nil }
            self.init(hour: h, minute: m)
        }
        /// The start of a card in Clock: "11:45AM, Alarm, On", "19:30, Alarm, Off".
        public init?(card: String) {
            let head = card.prefix { $0 != "," }
            guard let colon = head.firstIndex(where: { $0 == ":" || $0 == "." }), let h = ClockAction.number(head[..<colon]) else { return nil }
            let rest = head[head.index(after: colon)...]
            guard rest.count >= 2, let m = ClockAction.number(rest.prefix(2)) else { return nil }
            let half = rest.dropFirst(2).filter(\.isLetter).lowercased()
            switch half {
            case "": self.init(hour: h, minute: m)
            case "am" where (1...12).contains(h): self.init(hour: h % 12, minute: m)
            case "pm" where (1...12).contains(h): self.init(hour: h % 12 + 12, minute: m)
            default: return nil
            }
        }
    }

    /// `near`: said without am or pm.
    public enum Which: Equatable, Sendable { case only, all, at(Time), near(Time) }

    /// The pages of Clock, by the names of their buttons.
    public enum Page: String, Sendable { case worldClock = "World Clock", alarms = "Alarms", stopwatch = "Stopwatch", timers = "Timers" }

    case show(Page)
    /// The sound of a timer that ended, or of an alarm.
    case stopRinging
    case stopwatch(Stopwatch)
    case timer(hours: Int, minutes: Int, seconds: Int)
    case timerPause, timerResume, timerCancel
    case alarm(Time)
    case alarmSwitch(Which, on: Bool)
    case alarmDelete(Which)

    static func number(_ s: Substring) -> Int? { !s.isEmpty && s.allSatisfy { $0.isASCII && $0.isNumber } ? Int(s) : nil }

    static func parse(_ words: [String]) -> ClockAction? {
        guard (2...3).contains(words.count) else { return nil }
        if words.count == 2, words[1] == "show" {
            return ["worldclock": Page.worldClock, "alarm": .alarms, "stopwatch": .stopwatch, "timer": .timers][words[0]].map { .show($0) }
        }
        switch words[0] {
        case "ring": return words == ["ring", "stop"] ? .stopRinging : nil
        case "stopwatch": return words.count == 2 ? Stopwatch(rawValue: words[1]).map { .stopwatch($0) } : nil
        case "timer":
            guard words.count == 2 else { return nil }
            switch words[1] {
            case "pause": return .timerPause
            case "resume": return .timerResume
            case "cancel": return .timerCancel
            default:
                let p = words[1].split(separator: ":", omittingEmptySubsequences: false).map(number)
                guard p.count == 3, let h = p[0], let m = p[1], let s = p[2], h < 24, m < 60, s < 60, h + m + s > 0 else { return nil }
                return .timer(hours: h, minutes: m, seconds: s)
            }
        case "alarm":
            if words.count == 2, let t = Time(words[1]) { return .alarm(t) }
            var which = Which.only
            if words.count == 3 {
                let near = words[1].hasSuffix("?")
                if words[1] == "all" { which = .all } else if let t = Time(near ? String(words[1].dropLast()) : words[1]) { which = near ? .near(t) : .at(t) } else { return nil }
            }
            switch words[words.count - 1] {
            case "on": return .alarmSwitch(which, on: true)
            case "off": return .alarmSwitch(which, on: false)
            case "delete": return which == .all ? nil : .alarmDelete(which)
            default: return nil
            }
        default: return nil
        }
    }
}
