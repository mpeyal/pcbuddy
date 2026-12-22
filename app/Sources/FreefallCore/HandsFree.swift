import Foundation

/// The hands-free switch: the word in `~/.freefall/handsfree`, which the brain
/// reads every second (src/freefall/audio/handsfree.py). No file means off.
public enum HandsFree {
    public enum Setting: String, Sendable {
        case on  // "Hey Buddy" once, then commands until "stop" or "quit"
        case wake  // "Hey Buddy" before every request
        case off
    }

    public static let explainer =
        "Say \u{201C}Hey Buddy\u{201D} once, then just say what you want, with no keys held. \u{201C}Stop\u{201D} ends a task; "
        + "\u{201C}quit\u{201D}, or \u{201C}stop\u{201D} with nothing running, puts it back to sleep. While this is on the microphone stays open and your speech is turned into "
        + "text on this Mac; talk that does not sound like a command is dropped here and never sent. While a video or a "
        + "call uses sound, start each request with \u{201C}Hey Buddy\u{201D}. It needs a speech model picked below."
    public static let wakeOnly = "Require \u{201C}Hey Buddy\u{201D} before every request"

    public static func url(home: URL = FileManager.default.homeDirectoryForCurrentUser) -> URL {
        home.appendingPathComponent(".freefall/handsfree")
    }

    public static func setting(at url: URL = url()) -> Setting {
        let text = try? String(contentsOf: url, encoding: .utf8)
        return text.flatMap { Setting(rawValue: $0.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()) } ?? .off
    }

    public static func isOn(at url: URL = url()) -> Bool { setting(at: url) != .off }

    @discardableResult
    public static func set(_ setting: Setting, at url: URL = url()) -> Bool {
        do {
            try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true,
                                                    attributes: [.posixPermissions: 0o700])
            try Data((setting.rawValue + "\n").utf8).write(to: url, options: .atomic)
            return true
        } catch {
            return false
        }
    }
}
