import AppKit
import ImageIO

/// Pictures one after another over the whole screen (personal build). Preview's
/// own slideshow shows one window only, so not the pictures in a folder's folders.
/// Escape, a click, "stop" or any other command ends it; the arrows and space work.
@MainActor final class Slideshow {
    static let shared = Slideshow()
    static let seconds = 4.0

    private final class Screen: NSWindow {
        var key: ((UInt16) -> Void)?
        override var canBecomeKey: Bool { true }
        override func keyDown(with event: NSEvent) { key?(event.keyCode) }
        override func mouseDown(with event: NSEvent) { key?(53) }
    }

    private var window: Screen?
    private var pictures: [String] = []
    private(set) var at = 0
    private var turn = 0
    private var paused = false
    private var timer: Timer?
    private var awake: NSObjectProtocol?
    private var ended = Date.distantPast

    var running: Bool { window != nil }

    func show(_ paths: [String]) {
        end()
        guard !paths.isEmpty, let screen = NSScreen.main else { return }
        pictures = paths
        at = 0
        paused = false
        let w = Screen(contentRect: screen.frame, styleMask: .borderless, backing: .buffered, defer: false)
        w.isReleasedWhenClosed = false
        w.level = NSWindow.Level(rawValue: NSWindow.Level.mainMenu.rawValue + 1)  // over the menu bar, under Freefall's label
        w.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        w.backgroundColor = .black
        let view = NSView(frame: screen.frame)
        view.wantsLayer = true
        view.layer?.backgroundColor = .black
        view.layer?.contentsGravity = .resizeAspect
        w.contentView = view
        w.key = { [weak self] in self?.pressed($0) }
        window = w
        awake = ProcessInfo.processInfo.beginActivity(options: .idleDisplaySleepDisabled, reason: "slideshow")
        NSApp.activate(ignoringOtherApps: true)
        w.makeKeyAndOrderFront(nil)
        NSCursor.setHiddenUntilMouseMoves(true)
        load(step: 1)
    }

    @discardableResult func end() -> Bool {
        guard let w = window else { return false }
        timer?.invalidate()
        timer = nil
        turn += 1
        ended = Date()
        w.orderOut(nil)
        window = nil
        pictures = []
        if let awake { ProcessInfo.processInfo.endActivity(awake) }
        awake = nil
        return true
    }

    private func pressed(_ key: UInt16) {
        switch key {
        case 53: end()
        case 49:
            paused.toggle()
            if paused { timer?.invalidate() } else { move(1) }
        case 123, 126: move(-1)
        case 124, 125: move(1)
        default: break
        }
    }

    private func move(_ step: Int) {
        guard !pictures.isEmpty else { return }
        at = (at + step + pictures.count) % pictures.count
        load(step: step)
    }

    /// Reads one picture at screen size, away from the main thread. One that cannot be read is left out.
    private func load(step: Int) {
        guard let w = window, pictures.indices.contains(at) else { return }
        timer?.invalidate()
        turn += 1
        let mine = turn, path = pictures[at], size = max(w.frame.width, w.frame.height) * w.backingScaleFactor
        DispatchQueue.global(qos: .userInitiated).async {
            nonisolated(unsafe) let image = Self.picture(path, size: size)
            DispatchQueue.main.async { MainActor.assumeIsolated { self.put(image, turn: mine, step: step) } }
        }
    }

    private func put(_ image: CGImage?, turn mine: Int, step: Int) {
        guard mine == turn, let layer = window?.contentView?.layer else { return }
        guard let image else {
            pictures.remove(at: at)
            if pictures.isEmpty { end(); return }
            at = (step < 0 ? at - 1 + pictures.count : at) % pictures.count
            load(step: step)
            return
        }
        let fade = CATransition()
        fade.type = .fade
        fade.duration = 0.5
        layer.add(fade, forKey: "contents")
        layer.contents = image
        guard !paused, pictures.count > 1 else { return }
        timer = Timer.scheduledTimer(withTimeInterval: Self.seconds, repeats: false) { [weak self] _ in
            MainActor.assumeIsolated { self?.move(1) }
        }
    }

    nonisolated static func picture(_ path: String, size: CGFloat) -> CGImage? {
        guard let source = CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL, nil) else { return nil }
        let options: [CFString: Any] = [kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceCreateThumbnailWithTransform: true,
                                        kCGImageSourceShouldCacheImmediately: true, kCGImageSourceThumbnailMaxPixelSize: size]
        return CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary)
    }

    /// Any other request ends it. From any thread, without waiting.
    nonisolated static func leave() {
        DispatchQueue.main.async { MainActor.assumeIsolated { _ = shared.end() } }
    }

    /// From any thread. False: none was running just now.
    nonisolated static func stop() -> Bool {
        let ending = { MainActor.assumeIsolated { shared.end() || Date().timeIntervalSince(shared.ended) < 5 } }
        return Thread.isMainThread ? ending() : DispatchQueue.main.sync(execute: ending)
    }
}
