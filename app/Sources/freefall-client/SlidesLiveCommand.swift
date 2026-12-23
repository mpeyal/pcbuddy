import AppKit
import FreefallClient
import FreefallCore

/// `freefall-client slides-live`: the page maker of the app on its own, for
/// trying it in the real PowerPoint. Reads `slides.live` data as one JSON object
/// per line (`pages.live` data for Word, `web.live` for Google) and writes each `slides.result` the same way. The cursors can be
/// seen in screenshots here.
enum SlidesLiveCommand {
    static func run() -> Never {
        setvbuf(stdout, nil, _IONBF, 0)
        let app = NSApplication.shared
        app.setActivationPolicy(.accessory)
        let slides = LiveSlides(), pages = LivePages(), web = LiveWeb()
        let reply = { (r: SlidesResult) in if let d = try? JSONEncoder().encode(r) { print(String(decoding: d, as: UTF8.self)) } }
        let word = CommandLine.arguments.contains("--word"), google = CommandLine.arguments.contains("--google")
        Thread.detachNewThread {
            while let line = readLine() {
                let data = Data(line.utf8)
                DispatchQueue.main.async {
                    if word, let m = try? JSONDecoder().decode(PagesLive.self, from: data) {
                        pages.run(m, reply: reply)
                    } else if google, let m = try? JSONDecoder().decode(WebLive.self, from: data) {
                        web.run(m, reply: reply)
                    } else if let m = try? JSONDecoder().decode(SlidesLive.self, from: data) {
                        slides.run(m, reply: reply)
                    }
                }
            }
            exit(0)
        }
        app.run()
        exit(0)
    }
}
