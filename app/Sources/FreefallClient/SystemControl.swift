import AppKit
import AudioToolbox
import CoreAudio
import CoreWLAN
import FreefallCore

/// Carries out a `SystemAction`. Returns an error or nil. Restart and shut
/// down go through macOS's own box, which waits a minute and lets apps ask
/// about unsaved work, after Freefall has asked too.
enum SystemControl {
    static func run(_ action: SystemAction, file: (String) -> String?, app path: (String) -> String?) -> String? {
        switch action {
        case .settings(let pane):
            guard let url = URL(string: "x-apple.systempreferences:" + pane) else { return "open_failed" }
            let cfg = NSWorkspace.OpenConfiguration()
            cfg.activates = true
            let done = DispatchSemaphore(value: 0)
            nonisolated(unsafe) var failed = false
            NSWorkspace.shared.open(url, configuration: cfg) { _, e in
                failed = e != nil
                done.signal()
            }
            if done.wait(timeout: .now() + 5) == .timedOut { return "open_timeout" }
            return failed ? "open_failed" : nil
        case .quit(let name):
            // As "Quit" in the app's own menu: it may ask about unsaved work, and then it stays.
            guard let app = WindowControl.app(name) ?? WindowControl.menuBarApp(name), app.bundleIdentifier != "com.apple.finder" else { return "not_running" }
            guard app.terminate() else { return "still_open" }
            for _ in 0..<60 {  // 6 s
                if app.isTerminated || kill(app.processIdentifier, 0) != 0 { return nil }
                Thread.sleep(forTimeInterval: 0.1)
            }
            app.activate()  // its question is in front
            return "still_open"
        case .quitAll:
            // Terminal stays: closing it would end what runs in it.
            let stay = ["com.apple.finder", "com.apple.Terminal", "com.googlecode.iterm2"]
            let apps = WindowControl.open.filter { !stay.contains($0.bundleIdentifier ?? "") }
            for a in apps { a.terminate() }
            for _ in 0..<80 where apps.contains(where: { !$0.isTerminated && kill($0.processIdentifier, 0) == 0 }) { Thread.sleep(forTimeInterval: 0.1) }
            guard let left = apps.first(where: { !$0.isTerminated && kill($0.processIdentifier, 0) == 0 }) else { return nil }
            left.activate()  // its question is in front
            return "some_open"
        case .install(let name): return AppInstaller().run(name)
        case .eject(let name): return SetupDisks().run(name)
        case .dockAdd(let name):
            let running = WindowControl.app(name)?.bundleURL?.path
            guard let app = running ?? path(name) else { return "not_running" }  // no such app: see Executor.performSystem
            return DockControl.add(app)
        case .dockRemove(let name): return DockControl.remove(name)
        case .window(let what, let app): return WindowControl.run(what, app: app)
        case .dark(let on):
            // What System Settings itself calls; there is no public way without a permission box.
            guard let lib = dlopen("/System/Library/PrivateFrameworks/SkyLight.framework/SkyLight", RTLD_LAZY),
                  let set = dlsym(lib, "SLSSetAppearanceThemeLegacy"), let get = dlsym(lib, "SLSGetAppearanceThemeLegacy") else { return "system_failed" }
            unsafeBitCast(set, to: (@convention(c) (Bool) -> Void).self)(on)
            return unsafeBitCast(get, to: (@convention(c) () -> Bool).self)() == on ? nil : "system_failed"
        case .wifi(let on):
            guard let wifi = CWWiFiClient.shared().interface() else { return "system_failed" }
            do { try wifi.setPower(on) } catch { return "system_failed" }
            return wifi.powerOn() == on ? nil : "system_failed"
        case .wallpaper(let name):
            guard let path = file(name) else { return "open_not_found" }
            let url = URL(fileURLWithPath: path)
            for screen in NSScreen.screens {
                do { try NSWorkspace.shared.setDesktopImageURL(url, for: screen, options: [:]) } catch { return "system_failed" }
            }
            return nil
        case .sleep:
            let p = Process()
            p.executableURL = URL(fileURLWithPath: "/usr/bin/pmset")
            p.arguments = ["sleepnow"]
            do { try p.run() } catch { return "system_failed" }
            return nil
        case .volume(let level):
            guard let device = speaker(), let now = sound(device, volumeProperty, Float32(0)) else { return "no_volume" }
            let next = Float32(level.applied(to: Double(now)))
            guard set(device, volumeProperty, next) else { return "no_volume" }
            // As the keys do: louder ends mute.
            if next > 0, level != .by(0), next >= now { _ = set(device, muteProperty, UInt32(0)) }
            return nil
        case .mute(let on):
            guard let device = speaker() else { return "no_volume" }
            return set(device, muteProperty, UInt32(on ? 1 : 0)) ? nil : "no_volume"
        case .brightness(let level):
            // What the brightness keys use; there is no public way. Only the built-in display and Apple's own have it.
            guard let lib = dlopen("/System/Library/PrivateFrameworks/DisplayServices.framework/DisplayServices", RTLD_LAZY),
                  let read = dlsym(lib, "DisplayServicesGetBrightness"), let write = dlsym(lib, "DisplayServicesSetBrightness") else { return "no_brightness" }
            let get = unsafeBitCast(read, to: (@convention(c) (CGDirectDisplayID, UnsafeMutablePointer<Float>) -> Int32).self)
            let put = unsafeBitCast(write, to: (@convention(c) (CGDirectDisplayID, Float) -> Int32).self)
            var ids = [CGDirectDisplayID](repeating: 0, count: 8), count: UInt32 = 0
            guard CGGetOnlineDisplayList(8, &ids, &count) == .success else { return "no_brightness" }
            var done = false
            for id in ids.prefix(Int(count)) {
                var now: Float = 0
                // Never quite dark: the user must still see the screen to undo it.
                if get(id, &now) == 0, put(id, Float(level.applied(to: Double(now), floor: 0.05))) == 0 { done = true }
            }
            return done ? nil : "no_brightness"
        case .clock(let action): return ClockControl.run(action)
        case .restart: return ask(kAEShowRestartDialog)
        case .shutDown: return ask(kAEShowShutdownDialog)
        }
    }

    private static let volumeProperty = kAudioHardwareServiceDeviceProperty_VirtualMainVolume
    private static let muteProperty = kAudioDevicePropertyMute

    /// The output in use now.
    private static func speaker() -> AudioDeviceID? {
        var id = AudioDeviceID(0), size = UInt32(MemoryLayout<AudioDeviceID>.size)
        var a = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDefaultOutputDevice, mScope: kAudioObjectPropertyScopeGlobal,
                                           mElement: kAudioObjectPropertyElementMain)
        return AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &a, 0, nil, &size, &id) == noErr && id != 0 ? id : nil
    }

    private static func sound<T: BitwiseCopyable>(_ device: AudioDeviceID, _ property: AudioObjectPropertySelector, _ start: T) -> T? {
        var a = AudioObjectPropertyAddress(mSelector: property, mScope: kAudioDevicePropertyScopeOutput, mElement: kAudioObjectPropertyElementMain)
        var v = start, size = UInt32(MemoryLayout<T>.size)
        return AudioObjectGetPropertyData(device, &a, 0, nil, &size, &v) == noErr ? v : nil
    }

    private static func set<T: BitwiseCopyable>(_ device: AudioDeviceID, _ property: AudioObjectPropertySelector, _ value: T) -> Bool {
        var a = AudioObjectPropertyAddress(mSelector: property, mScope: kAudioDevicePropertyScopeOutput, mElement: kAudioObjectPropertyElementMain)
        var v = value
        return AudioObjectSetPropertyData(device, &a, 0, nil, UInt32(MemoryLayout<T>.size), &v) == noErr
    }

    private static func ask(_ event: AEEventID) -> String? {
        let e = NSAppleEventDescriptor(eventClass: AEEventClass(kCoreEventClass), eventID: event,
                                       targetDescriptor: NSAppleEventDescriptor(bundleIdentifier: "com.apple.loginwindow"),
                                       returnID: AEReturnID(kAutoGenerateReturnID), transactionID: AETransactionID(kAnyTransactionID))
        do { _ = try e.sendEvent(options: [.noReply], timeout: 5) } catch { return "system_failed" }
        return nil
    }
}
