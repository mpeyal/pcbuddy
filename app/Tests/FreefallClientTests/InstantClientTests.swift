import CoreGraphics
import AppKit
import ApplicationServices
import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// Instant commands and pointer tolerance on the client. Offline: nothing is
/// opened, posted or captured (`performOpen` is replaced).
@Suite struct InstantClientTests {
    final class Opens { var calls: [(OpenTarget, Bool)] = [] }

    func executor(_ mode: InputMode, target: String? = nil, opens: Opens) -> Executor {
        let e = Executor(mode: mode, targetApp: target)
        e.resolveOpen = { name in
            switch name.lowercased() {
            case "safari": return .app(path: "/Applications/Safari.app")
            case "fixtureapp": return .app(path: "/tmp/FixtureApp.app")
            case "downloads": return .folder(path: "/Homes/me/Downloads")
            default: return nil
            }
        }
        e.performOpen = { t, activate in
            opens.calls.append((t, activate))
            return nil
        }
        return e
    }

    @Test func webAndDraftUseOnlyTheWorkspace() throws {
        let opens = Opens()
        for (address, kind) in [("https://example.com", "url"), ("http://example.com/a", "url"),
                                ("mailto:a@example.com?subject=Hi%20there", "draft")] {
            let url = try #require(URL(string: address))
            let count = opens.calls.count
            let dry = executor(.dryRun, opens: opens).execute(.open(target: address), mapping: nil)
            #expect(dry.ok && dry.observed["open"] == kind && opens.calls.count == count)
            let guide = executor(.guide, opens: opens).execute(.open(target: address), mapping: nil)
            #expect(!guide.ok && opens.calls.count == count)
            let drive = executor(.drive, opens: opens)
            let result = drive.execute(.open(target: address), mapping: nil)
            #expect(result.ok && opens.calls.count == count + 1 && drive.postedCount == 0)
            #expect(opens.calls.last?.0 == .link(url: url, browser: nil))
            #expect(opens.calls.last?.1 == true)
        }
    }

    @Test func backgroundLinksRouteToTheHandlerAndShowIt() {
        let opens = Opens()
        let e = executor(.background, opens: opens)
        e.defaultHandler = { _ in URL(fileURLWithPath: "/Applications/Browser.app") }
        e.runningPID = { $0 == "/Applications/Browser.app" ? 4242 : nil }
        #expect(e.execute(.open(target: "https://example.com"), mapping: nil).ok)
        #expect(e.lastPID == 4242 && opens.calls.first?.1 == true)
    }

    @Test func privateLinksRequireTheBoundBrowser() throws {
        let opens = Opens()
        let e = executor(.drive, target: "Test Browser", opens: opens)
        let url = try #require(URL(string: "https://example.com"))
        let command = Command.open(target: url.absoluteString)
        #expect(e.execute(command, mapping: nil).error == "off_target_app")
        let browser = URL(fileURLWithPath: "/Applications/Test Browser.app")
        e.targetBrowser = { browser }
        #expect(e.execute(.open(target: "mailto:a@example.com"), mapping: nil).error == "off_target_app")
        #expect(opens.calls.isEmpty)
        #expect(e.execute(command, mapping: nil).ok)
        #expect(opens.calls.first?.0 == .link(url: url, browser: browser))
    }

    @Test func invalidLinksNeverReachTheWorkspace() {
        let opens = Opens()
        let e = executor(.drive, opens: opens)
        for address in ["file:///tmp/test", "custom:hello", "ftp://example.com"] {
            #expect(e.execute(.open(target: address), mapping: nil).error == "open_scheme_refused")
        }
        for address in ["https:///missing", "http://user@example.com", "mailto:a@example.com?attach=example",
                        "mailto:a@example.com?subject=x%0Aheader", "https://example.com/%00"] {
            #expect(e.execute(.open(target: address), mapping: nil).error == "open_invalid_url")
        }
        #expect(opens.calls.isEmpty)
    }

    /// Release-lead check (#134): only http, https and mailto reach the
    /// workspace. Anything that names another handler, a file or a script is
    /// refused here too, whatever the brain sent, in every acting mode.
    @Test func mustDenySchemesNeverReachTheWorkspace() {
        let opens = Opens()
        let refused = [
            "file:///Applications/Calculator.app", "FILE:///etc/passwd", "javascript:alert(1)",
            "JavaScript:alert(document.cookie)", "data:text/html,hello", "vbscript:msgbox(1)",
            "ssh://user@example.org", "smb://server/share", "afp://server/share", "vnc://example.org",
            "tel:+15555550100", "facetime:someone@example.org",
            "x-apple.systempreferences:com.apple.preference.security", "itms-apps://apps.apple.com/app/id1",
            "vscode://file/tmp/run.sh", "shortcuts://run-shortcut?name=Anything", "terminal:ls",
        ]
        for mode in [InputMode.drive, .background] {
            let e = executor(mode, opens: opens)
            for address in refused {
                #expect(e.execute(.open(target: address), mapping: nil).error == "open_scheme_refused", "\(address)")
            }
            for address in ["mailto:a@example.org?cc=b@example.org", "mailto:a@example.org,b@example.org",
                            "https://example.org/%E2%80%AEfdp.exe", "https://user:secret@example.org"] {
                #expect(e.execute(.open(target: address), mapping: nil).error == "open_invalid_url", "\(address)")
            }
        }
        #expect(opens.calls.isEmpty)
    }

    @Test func openFollowsTheMode() {
        let opens = Opens()
        // Dry-run resolves and reports, opens nothing.
        var out = executor(.dryRun, opens: opens).execute(.open(target: "Safari"), mapping: nil)
        #expect(out.ok && out.via == "dry-run" && out.observed["open"] == "app" && out.planned.isEmpty)
        #expect(opens.calls.isEmpty)
        // Background and drive bring it forward (personal build).
        out = executor(.background, opens: opens).execute(.open(target: "Safari"), mapping: nil)
        #expect(out.ok && out.via == "workspace")
        out = executor(.drive, opens: opens).execute(.open(target: "downloads"), mapping: nil)
        #expect(out.ok && out.observed["open"] == "folder")
        #expect(opens.calls.map(\.1) == [true, true])
        // Not found, in every mode, and no event is ever posted (Guide refuses
        // before it even looks the name up).
        for mode in InputMode.allCases {
            let e = executor(mode, opens: opens)
            let miss = e.execute(.open(target: "Nonexistent"), mapping: nil)
            #expect(!miss.ok && miss.error == (mode == .guide ? Executor.guideRefusal : "open_not_found") && e.postedCount == 0)
        }
        #expect(opens.calls.count == 2)
    }

    @Test func textOutsideATextFieldGoesKeyByKey() {
        let out = Executor.keyByKey([OSEvent(.unicode, text: "12*7")]).filter { $0.kind == .unicode }
        #expect(out.map(\.text) == ["1", "2", "*", "7"] && out.map(\.key) == ["1", "2", "*", "7"])
        let long = [OSEvent(.unicode, text: String(repeating: "a", count: 201))]
        #expect(Executor.keyByKey(long).count == 1)
    }

    @Test func aPointOnASliderIsAShareOfIt() {
        let f = CGRect(x: 100, y: 50, width: 116, height: 16)
        #expect(Executor.share(of: CGPoint(x: 100, y: 58), in: f) == 0)
        #expect(Executor.share(of: CGPoint(x: 60, y: 58), in: f) == 0)
        #expect(Executor.share(of: CGPoint(x: 158, y: 58), in: f) == 0.5)
        #expect(Executor.share(of: CGPoint(x: 215, y: 58), in: f) == 1)
        let tall = CGRect(x: 0, y: 0, width: 16, height: 116)
        #expect(Executor.share(of: CGPoint(x: 8, y: 0), in: tall) == 1)
    }

    @Test func longTextIsTypedInPiecesThatCanBeStopped() throws {
        let text = String(repeating: "A farmer wakes early. ", count: 30)
        let out = Executor.live([OSEvent(.unicode, text: text)])
        let typed = out.filter { $0.kind == .unicode }
        #expect(typed.compactMap(\.text).joined() == text && typed.allSatisfy { ($0.text ?? "").count <= 3 })
        let ms = out.reduce(0) { $0 + $1.ms }
        #expect(ms > 3000 && ms <= 5200)
        #expect(Executor.live([OSEvent(.unicode, text: "short")]).count == 1)
        #expect(Executor.words("A farmer\u{2019}s  day\nends ") == ["A", " farmer\u{2019}s", "  day", "\nends", " "])

        let poster = RecordingPoster(), e = Executor(mode: .background, targetApp: nil, poster: poster)
        e.interruption.set(true)
        #expect(throws: Executor.Interrupted.self) { try e.postAll(out, to: .process(1)) }
        #expect(e.postedCount == 0)
        e.interruption.set(false)
        try e.postAll(Array(out.prefix(4)), to: .process(1))
        #expect(e.postedCount == 2)
    }

    @Test func aTextAreaIsFilledWordByWordAndNeverTwice() {
        let text = "A farmer wakes before the sun and feeds the animals."
        func run(cursorMoves: Bool = true, takesWords: Bool = true, wholeValue: Bool = true, stopAt: Int = .max) -> (ExecOutcome?, String, Int) {
            let e = Executor(mode: .background, targetApp: nil, poster: RecordingPoster())
            e.axTypeSleep = { _ in }
            var value = "Notes: ", at = 7, sets = 0
            let field = Executor.AXTextField(
                readValue: { value }, isSettable: { $0 == kAXSelectedTextAttribute || (wholeValue && $0 == kAXValueAttribute) },
                set: { name, new in
                    sets += 1
                    if sets == stopAt { e.interruption.set(true) }
                    if name == kAXValueAttribute { value = new; return true }
                    guard takesWords else { return false }
                    value.insert(contentsOf: new, at: value.index(value.startIndex, offsetBy: at))
                    if cursorMoves { at += new.count }
                    return true
                })
            return (e.axType(text, field: field, planned: [], live: true), value, sets)
        }
        var (out, value, sets) = run()
        #expect(out?.ok == true && out?.via == "ax-insert" && value == "Notes: " + text && sets == 10)
        (out, value, sets) = run(cursorMoves: false)  // words would come out backwards
        #expect(out?.ok == true && out?.via == "ax-value" && value == "Notes: " + text)
        (out, value, sets) = run(cursorMoves: false, wholeValue: false)
        #expect(out?.ok == false && out?.error == "typing_unverified")
        (out, value, sets) = run(takesWords: false)
        #expect(out?.ok == true && out?.via == "ax-value" && value == "Notes: " + text)
        (out, value, sets) = run(stopAt: 4)
        #expect(out?.ok == false && out?.error == "stopped" && value == "Notes: A farmer wakes before" && sets == 4)
    }

    @Test func systemActionsAreParsedStrictlyAndCarriedOutOnce() {
        #expect(SystemAction.parse("Safari") == nil && SystemAction.parse("System Settings") == nil && SystemAction.parse("system") == nil)
        #expect(SystemAction.parse("system dark mode") == .some(.dark(true)) && SystemAction.parse("System  Restart") == .some(.restart))
        #expect(SystemAction.parse("system bluetooth settings") == .some(.settings(pane: "com.apple.BluetoothSettings")))
        #expect(SystemAction.parse("system wallpaper ~/Pictures/Red Rose") == .some(.wallpaper("~/Pictures/Red Rose")))
        #expect(SystemAction.parse("system quit Google Chrome") == .some(.quit(app: "Google Chrome")))
        let open = ["Firefox", "Google Chrome", "Microsoft Word", "Microsoft PowerPoint", "zoom.us", "Google Docs"]
        for (said, i) in [("firefox", 0), ("Chrome", 1), ("word", 2), ("Power Point", 3), ("PowerPoint", 3), ("Google Chrome", 1)] {
            #expect(SystemAction.openApp(said, in: open) == i, "\(said)")
        }
        for said in ["Google", "Microsoft", "Safari", "fox and", "", "."] { #expect(SystemAction.openApp(said, in: open) == nil, "\(said)") }
        #expect(SystemAction.parse("system restart now") == .some(nil) && SystemAction.parse("system secret settings") == .some(nil))
        #expect(SystemAction.parse("system volume 40") == .some(.volume(.to(40))) && SystemAction.parse("system volume up") == .some(.volume(.by(12))))
        #expect(SystemAction.parse("system brightness down 30") == .some(.brightness(.by(-30))) && SystemAction.parse("system unmute") == .some(.mute(false)))
        for bad in ["system volume", "system volume 140", "system volume -5", "system volume up up", "system brightness bright", "system volume 40 now"] {
            #expect(SystemAction.parse(bad) == .some(nil), "\(bad)")
        }
        #expect(SystemAction.Level.by(-30).applied(to: 0.2, floor: 0.05) == 0.05 && SystemAction.Level.by(30).applied(to: 0.9) == 1 && SystemAction.Level.to(0).applied(to: 1) == 0)
        func clock(_ s: String) -> ClockAction? { if case .clock(let c)?? = SystemAction.parse("system " + s) { return c } else { return nil } }
        let seven = ClockAction.Time(hour: 7, minute: 30)!
        #expect(clock("alarm 07:30") == .alarm(seven) && clock("alarm 07:30 off") == .alarmSwitch(.at(seven), on: false) && clock("alarm 07:30? on") == .alarmSwitch(.near(seven), on: true))
        #expect(clock("alarm all off") == .alarmSwitch(.all, on: false) && clock("alarm delete") == .alarmDelete(.only) && clock("timer 1:20:00") == .timer(hours: 1, minutes: 20, seconds: 0))
        #expect(clock("alarm show") == .show(.alarms) && clock("timer show") == .show(.timers) && clock("stopwatch show") == .show(.stopwatch) && clock("worldclock show") == .show(.worldClock))
        #expect(clock("timer pause") == .timerPause && clock("stopwatch lap") == .stopwatch(.lap))
        for bad in ["alarm", "alarm 24:00", "alarm 7", "alarm all delete", "timer 0:00:00", "timer 10", "timer 25:00:00", "stopwatch", "stopwatch fly", "alarm 07:30 maybe"] { #expect(clock(bad) == nil, "\(bad)") }
        // What rings: the names its notification gives.
        #expect(clock("ring stop") == .stopRinging && clock("ring") == nil && clock("ring start") == nil)
        let own = { (n: String) in "Name:\(n)\nTarget:0x0\nSelector:(null)" }
        #expect(ClockRing.kind("Clock, Timer", ["AXPress", own("Show Details"), own("Repeat"), own("Stop"), own("Close")]) == .timer)
        #expect(ClockRing.kind("Clock, Alarm", ["AXPress", own("Snooze"), own("Stop")]) == .alarm && ClockRing.kind("Clock, Alarm", [own("Stop")]) == .alarm)
        #expect(ClockRing.kind("Clock, Timer", ["AXPress", own("Close")]) == nil && ClockRing.kind("Messages, Clock, Stop", [own("Stop"), own("Repeat")]) == nil)
        #expect(ClockRing.action("Stop", in: [own("Stop it"), own("Stop")]) == own("Stop") && ClockRing.action("Stop", in: [own("Stop it")]) == nil)
        let rang = Date()
        #expect(!TimerSilencer.isDue(since: rang, now: rang + 1.5) && TimerSilencer.isDue(since: rang, now: rang + 2))
        #expect(ClockControl.isOn("1" as NSString) && ClockControl.isOn(NSNumber(value: 1)))  // an alarm's switch, a page
        #expect(!ClockControl.isOn("0" as NSString) && !ClockControl.isOn(NSNumber(value: 0)) && !ClockControl.isOn(nil))
        #expect(ClockAction.Time(card: "11:45AM, Alarm, On") == ClockAction.Time(hour: 11, minute: 45) && ClockAction.Time(card: "12:05\u{202F}AM, Gym, Off") == ClockAction.Time(hour: 0, minute: 5))
        #expect(ClockAction.Time(card: "7:30 PM, Alarm") == ClockAction.Time(hour: 19, minute: 30) && ClockAction.Time(card: "19:30, Alarm") == ClockAction.Time(hour: 19, minute: 30) && ClockAction.Time(card: "Alarm, On") == nil)
        let e = Executor(mode: .background, targetApp: nil)
        nonisolated(unsafe) var done: [SystemAction] = []
        e.performSystem = { done.append($0); return nil }
        #expect(e.execute(.open(target: "system shut down"), mapping: nil).ok && done == [.shutDown])
        #expect(e.execute(.open(target: "system nonsense"), mapping: nil).error == "open_not_found")
        let dry = Executor(mode: .dryRun)
        dry.performSystem = { done.append($0); return nil }
        #expect(dry.execute(.open(target: "system restart"), mapping: nil).ok && done.count == 1)
    }

    @Test func codeIsPastedAndTheClipboardComesBack() {
        #expect(Executor.isCode("for i in range(3):\n    print(i)") && Executor.isCode("int main() {\n}"))
        #expect(!Executor.isCode("Dear Anna,\nthank you.\nBest") && !Executor.isCode("print(1)"))
        let poster = RecordingPoster(), e = Executor(mode: .background, targetApp: nil, poster: poster)
        e.pasteboard = NSPasteboard(name: NSPasteboard.Name("freefall-test-\(UUID().uuidString)"))
        e.pasteboard.clearContents()
        e.pasteboard.setString("mine", forType: .string)
        var during: String?
        e.axTypeSleep = { _ in during = e.pasteboard.string(forType: .string) }
        let out = e.paste("a:\n  b", app: .application(pid: 1), pid: 1, planned: [])
        #expect(out.ok && out.via == "paste" && during == "a:\n  b" && e.pasteboard.string(forType: .string) == "mine")
        #expect(e.postedCount > 0)
        e.pasteboard.releaseGlobally()
    }

    @Test func slideshowStartsForTheFolderOpenedLastAndStops() {
        let e = Executor(mode: .background, targetApp: nil)
        nonisolated(unsafe) var asked: [String] = [], shown: [OpenTarget] = [], running = true
        e.resolveOpen = { asked.append($0); return $0 == "Trip" ? .folder(path: "/Homes/me/Trip") : .slideshow(pictures: $0.hasSuffix("Empty") ? [] : ["a.png"]) }
        e.performOpen = { t, _ in shown.append(t); return nil }
        e.endSlideshow = { running }
        #expect(e.execute(.open(target: "slideshow"), mapping: nil).ok && e.execute(.open(target: "Trip"), mapping: nil).ok)
        #expect(e.execute(.open(target: "slideshow"), mapping: nil).ok)
        #expect(asked == ["slideshow Pictures", "Trip", "slideshow /Homes/me/Trip"] && shown.last == .slideshow(pictures: ["a.png"]))
        #expect(e.execute(.open(target: "slideshow Empty"), mapping: nil).error == "open_no_pictures")
        #expect(e.execute(.open(target: "slideshow stop"), mapping: nil).ok)
        running = false
        #expect(e.execute(.open(target: "slideshow stop"), mapping: nil).error == "no_slideshow")
    }

    @Test @MainActor func doneStaysWhenTheBrainIsIdleAgain() {
        let m = BuddyModel()
        m.transcript("open Safari")
        m.set(state: .done)
        m.setLabel("")
        #expect(m.state == .done && m.labelText == "Done" && m.bubble == nil)
        m.setLabel("Listening")  // the user talks: at once
        #expect(m.state == .listening)
        m.showError("No app by that name")
        m.setLabel("")
        #expect(m.state == .error)
        m.setLabel("Working")  // the next job: at once
        #expect(m.state == .working)
    }

    @Test func privateModeNeverTakesTheFront() {
        let opens = Opens()
        #expect(executor(.background, target: "Safari", opens: opens).execute(.open(target: "Safari"), mapping: nil).ok)
        #expect(opens.calls.map(\.1) == [false])
    }

    /// Background mode stopped on step 1 with `no_target_app`: `open "Safari"`
    /// opened it without bringing it forward, and the next key had nowhere to
    /// go. The app just opened now receives keys and typing.
    @Test func afterABackgroundOpenKeysGoToThatApp() {
        let opens = Opens()
        let e = executor(.background, opens: opens)
        e.runningPID = { $0 == "/Applications/Safari.app" ? 4242 : nil }
        #expect(e.lastPID == nil)
        #expect(e.execute(.open(target: "Safari"), mapping: nil).ok)
        #expect(e.lastPID == 4242 && e.targetPID(at: nil) == 4242)
        // A folder opens in Finder and names no app to type into.
        #expect(e.execute(.open(target: "downloads"), mapping: nil).ok)
        #expect(e.lastPID == 4242)
        // An app that is not running yet (still launching) changes nothing.
        e.runningPID = { _ in nil }
        #expect(e.execute(.open(target: "Safari"), mapping: nil).ok && e.lastPID == 4242)
        // Dry-run and drive never retarget this way.
        for mode in [InputMode.dryRun, .drive] {
            let other = executor(mode, opens: opens)
            other.runningPID = { _ in 4242 }
            #expect(other.execute(.open(target: "Safari"), mapping: nil).ok && other.lastPID == nil)
        }
    }

    /// Demo parity: "take a screenshot of just the board, now paste that under
    /// the poem". `copy X Y W H` puts the picture the brain cut from the frame
    /// on the clipboard; nothing else is posted.
    @Test func copyPutsThePictureOnTheClipboardOnlyWhenActing() {
        let png = Data([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 1, 2, 3])
        #expect(CommandParser.parse("copy 10 20 300 200", width: 1280, height: 800)?.command == .copyRegion(x: 10, y: 20, w: 300, h: 200))
        for bad in ["copy 10 20 4 200", "copy 10 20", "copy 5000 20 300 200"] {
            #expect(CommandParser.parse(bad, width: 1280, height: 800)?.command == nil, "\(bad)")
        }
        let cmd = Command.copyRegion(x: 10, y: 20, w: 300, h: 200)
        #expect(cmd.isMutating && !cmd.isGuideSafe && !cmd.isShow && cmd.point == nil)
        for mode in InputMode.allCases {
            let e = Executor(mode: mode, targetApp: nil)
            var written: [Data] = []
            e.writeClipboard = { written.append($0); return true }
            let out = e.copyPicture(png)
            switch mode {
            case .guide:
                #expect(!out.ok && out.error == Executor.guideRefusal && written.isEmpty)
            case .dryRun:
                #expect(out.ok && out.via == "dry-run" && written.isEmpty)
            case .background, .drive:
                #expect(out.ok && out.via == "clipboard" && written == [png])
            }
            #expect(e.postedCount == 0)
            // No picture, or something that is not a PNG, never touches the clipboard.
            if mode != .guide {
                #expect(e.copyPicture(nil).error == "bad_command: copy came without a picture")
                #expect(e.copyPicture(Data("<html>".utf8)).error == "bad_command: copy came without a picture")
                #expect(e.execute(cmd, mapping: nil).ok == false)
            }
            #expect(written.count <= 1)
        }
        let failing = Executor(mode: .background, targetApp: nil)
        failing.writeClipboard = { _ in false }
        #expect(failing.copyPicture(png).error == "copy_failed")
        // The wire command carries the picture.
        let wire = try? JSONDecoder().decode(WireCommand.self, from: Data(#"{"cmd_id":"c_1","line":"copy 1 2 30 40","image":{"png":"iVBORw0KGgo=","width":30,"height":40}}"#.utf8))
        #expect(wire?.image?.png == "iVBORw0KGgo=" && wire?.image?.width == 30)
    }

    @Test func aTargetAppSessionOpensOnlyItsTarget() {
        let opens = Opens()
        let e = executor(.drive, target: "FixtureApp", opens: opens)
        #expect(e.execute(.open(target: "Safari"), mapping: nil).error == "off_target_app")
        #expect(e.execute(.open(target: "downloads"), mapping: nil).error == "off_target_app")
        #expect(e.execute(.open(target: "FixtureApp"), mapping: nil).ok)
        #expect(opens.calls.count == 1)
    }

    @Test func instantLinesParseOnTheClient() {
        // The lines src/freefall/instant.py sends.
        for line in ["scroll 64 48 0 360", "press control+tab", "press control+shift+tab", "press cmd+=", "press cmd+-",
                     "press cmd+t", "click 20 20", "click 20 20 right", "double 20 20", "type \"hi\"", "open \"Safari\""] {
            #expect(CommandParser.parse(line, width: 128, height: 96)?.command != nil, "\(line)")
        }
        // Dry-run plans the scroll as OS events without posting any.
        let e = Executor(mode: .dryRun)
        let m = Mapping(shotW: 128, shotH: 96, display: DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 64, heightPt: 48, scale: 2))
        let t0 = Date()
        let out = e.execute(CommandParser.parse("scroll 64 48 0 360")!.command!, mapping: m)
        #expect(out.ok && out.planned.contains { $0.kind == .scroll && $0.dy == -9 })
        #expect(Date().timeIntervalSince(t0) < 0.05)
    }

    @Test func takeoverUsesTheToleranceInDriveAndDryRunOnly() {
        var c = SessionConfig()
        #expect(c.pointerTolerance == .standard && c.takeoverTolerance == .standard)
        c.pointerTolerance = .assistive
        for (mode, want) in [(InputMode.drive, PointerTolerance.assistive), (.dryRun, .assistive), (.background, .standard)] {
            c.mode = mode
            #expect(c.takeoverTolerance == want)
        }
        let tap = UserInputTap(clock: SessionClock())
        tap.agentBusy = { true }
        tap.tolerance = .assistive
        #expect(tap.arbiter.minTravel == 48 && tap.arbiter.moveWindow == 0.5)
        tap.tolerance = .standard
        #expect(tap.arbiter.minTravel == 0 && tap.arbiter.moveWindow == 0.25 && tap.arbiter.moveThreshold == 3)
    }

    @Test func tapReadsThePointerLocation() {
        // A synthetic CGEvent, never posted.
        let ev = CGEvent(mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: CGPoint(x: 120, y: 80), mouseButton: .left)!
        let o = UserInputTap.observe(.mouseMoved, ev, time: 1)
        #expect(o?.kind == .mouseMove && o?.x == 120 && o?.y == 80)
        let key = CGEvent(keyboardEventSource: nil, virtualKey: 0, keyDown: true)!
        #expect(UserInputTap.observe(.keyDown, key, time: 1)?.x == nil)
    }
}
