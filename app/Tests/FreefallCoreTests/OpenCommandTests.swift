import Foundation
import Testing
@testable import FreefallCore

/// `open "name"`: the line instant commands send for "open Safari" and
/// "open the Downloads folder" (src/freefall/instant.py).
@Suite struct OpenCommandTests {
    @Test func parses() throws {
        #expect(CommandParser.parse("open \"Safari\"")?.command == .open(target: "Safari"))
        #expect(CommandParser.parse("open \"~/Projects\"")?.command == .open(target: "~/Projects"))
        #expect(CommandParser.parse("open \"\"")?.command == nil)
        #expect(CommandParser.parse("Open the app and click Send") == nil)  // prose
        let c = Command.open(target: "Safari")
        #expect(c.verb == "open" && c.isMutating && c.point == nil)
        var held = HeldState()
        #expect(try EventPlanner.plan(c, mapping: nil, held: &held).isEmpty)  // no input events
    }

    let home = "/Homes/me"
    let folders: Set<String> = ["/Homes/me", "/Homes/me/Downloads", "/Homes/me/Desktop", "/Homes/me/Projects", "/Applications"]
    let apps: [String: [String]] = [
        "/Applications": ["Safari.app", "Visual Studio Code.app", "Notes.txt"],
        "/System/Applications": ["System Settings.app", "Notes.app"],
        "/System/Applications/Utilities": ["Terminal.app"],
    ]

    @Test func filesOpenByNameButNeverPrograms() {
        let day = { (n: Double) in Date(timeIntervalSince1970: n * 86_400) }
        let disk: [String: [(name: String, changed: Date)]] = [
            "/Homes/me/Downloads": [("Sunflower_sky_backdrop.jpg", day(2)), ("sunflower-old.png", day(1)), ("sunflower.command", day(9)),
                                    ("sunflower.dmg", day(9)), ("sunflower.html", day(9)), (".sunflower.jpg", day(9)), ("Bill.pdf", day(3))],
            "/Homes/me/.ssh": [("key.txt", day(1))], "/Homes/me/Library": [("a.txt", day(1))], "/etc": [("a.txt", day(1))],
        ]
        func file(_ n: String) -> OpenTarget? { OpenTarget.resolveFile(n, home: "/Homes/me") { disk[$0] ?? [] } }
        #expect(file("~/Downloads/sunflower") == .file(path: "/Homes/me/Downloads/Sunflower_sky_backdrop.jpg"))
        #expect(file("~/Downloads/sunflower old") == .file(path: "/Homes/me/Downloads/sunflower-old.png"))
        #expect(file("bill.pdf") == .file(path: "/Homes/me/Downloads/Bill.pdf"))
        for bad in ["~/Downloads/sunflower.command", "~/Downloads/sunflower.dmg", "~/Downloads/sunflower.html", "~/.ssh/key.txt",
                    "~/Library/a.txt", "/etc/a.txt", "~/Downloads/../../../etc/a.txt", "~/Downloads/rose", "bill", "~/Downloads/"] {
            #expect(file(bad) == nil, "\(bad)")
        }
    }

    @Test func closeNamesOpenAndSlideshowsFindTheirPictures() {
        let disk: [String: [String]] = [
            "/Homes/me": ["Pictures", "Desktop", "Library", "Music"], "/Homes/me/Desktop": ["PICTURES", "Thesis draft", "Notes", "Motes"],
            "/Homes/me/Pictures": ["Camera Roll"],
            "/Applications": ["Safari.app", "Firefox.app", "Word.app"], "/System/Applications": ["Maps.app", "Mail.app"],
        ]
        let isFolder = { (p: String) in let u = p as NSString; return disk[u.deletingLastPathComponent]?.contains(u.lastPathComponent) == true }
        func close(_ n: String) -> OpenTarget? { OpenTarget.closest(n, home: "/Homes/me", isFolder: isFolder) { disk[$0] ?? [] } }
        for n in ["picture", "Pcitures", "pictues", "pictures"] { #expect(close(n) == .folder(path: "/Homes/me/Pictures"), "\(n)") }
        #expect(close("thesis drafts") == .folder(path: "/Homes/me/Desktop/Thesis draft"))
        #expect(close("fire fox") == .app(path: "/Applications/Firefox.app") && close("safary") == .app(path: "/Applications/Safari.app"))
        #expect(close("cameradol") == .folder(path: "/Homes/me/Pictures/Camera Roll"))  // "camera roll", misheard
        // Too different, equally close, or not the user's own.
        for n in ["banana studio", "votes", "libary", "map", "", "../Pictures"] { #expect(close(n) == nil, "\(n)") }

        let shots = ["/Homes/me/Pictures": ["a.png"], "/Homes/me/Desktop/PICTURES": ["b.jpg", "c.jpg"]]
        func show(_ n: String) -> OpenTarget? {
            OpenTarget.slideshow(n, home: "/Homes/me", isFolder: isFolder, list: { disk[$0] ?? [] }) { shots[$0] ?? [] }
        }
        #expect(show("pictures") == .slideshow(pictures: ["b.jpg", "c.jpg"]) && show("picture") == .slideshow(pictures: ["b.jpg", "c.jpg"]))
        #expect(show("~/Pictures") == .slideshow(pictures: ["a.png"]) && show("music") == .slideshow(pictures: []) && show("banana") == nil)
        #expect(OpenTarget.slideshowFolder("Slideshow my trip") == "my trip" && OpenTarget.slideshowFolder("slideshow") == "")
        #expect(OpenTarget.slideshowFolder("Slideshows") == nil)
    }

    func resolve(_ name: String) -> OpenTarget? {
        OpenTarget.resolve(name, home: home, isFolder: { folders.contains($0) }, list: { apps[$0] ?? [] })
    }

    @Test func resolvesFoldersAndApps() {
        #expect(resolve("downloads") == .folder(path: "/Homes/me/Downloads"))
        #expect(resolve("Desktop") == .folder(path: "/Homes/me/Desktop"))
        #expect(resolve("home") == .folder(path: "/Homes/me"))
        #expect(resolve("applications") == .folder(path: "/Applications"))
        #expect(resolve("~/Projects") == .folder(path: "/Homes/me/Projects"))
        #expect(resolve("~") == .folder(path: "/Homes/me"))
        #expect(resolve("safari") == .app(path: "/Applications/Safari.app"))
        #expect(resolve("visual studio code") == .app(path: "/Applications/Visual Studio Code.app"))
        #expect(resolve("System Settings") == .app(path: "/System/Applications/System Settings.app"))
        #expect(resolve("terminal.app") == .app(path: "/System/Applications/Utilities/Terminal.app"))
        #expect(resolve("Notes") == .app(path: "/System/Applications/Notes.app"))  // never Notes.txt
    }

    @Test func refusesFilesMissingThingsAndTraversal() {
        #expect(resolve("Nonexistent") == nil)
        #expect(resolve("") == nil)
        #expect(resolve("~/Projects/../../../etc") == nil)  // standardized, not a known folder
        #expect(resolve("/etc/passwd") == nil)  // only plain folders, never files
        #expect(resolve("~/Downloads/../Desktop") == .folder(path: "/Homes/me/Desktop"))
        #expect(resolve("Utilities/Terminal") == nil)  // app names have no slash
        #expect(resolve("~someone") == nil)
    }
}
