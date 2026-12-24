import Foundation
import Testing
@testable import FreefallCore

@Test func theSetupFileThatIsMeant() {
    func file(_ name: String, _ day: Double, _ kind: SetupFile.Kind = .image) -> SetupFile { SetupFile(path: "/d/" + name, date: Date(timeIntervalSince1970: day * 86400), kind: kind) }
    let parrot = file("ParrotReady-1.6.1-universal.dmg", 3), old = file("ParrotReady-1.5.dmg", 1), drive = file("GoogleDrive.pkg", 2, .package)
    let own = file("Freefall-macOS.dmg", 9), open = file("Duolingo English Test 4.8.2", 5, .volume)
    let all = [old, parrot, drive, own, open]
    #expect(SetupFile.choose("parrot ready", from: all) == parrot && SetupFile.choose("ParrotReady", from: all) == parrot)
    #expect(SetupFile.choose("Google Drive", from: all) == drive && SetupFile.choose("Duolingo", from: all) == open)
    #expect(SetupFile.choose("WhatsApp", from: all) == nil && SetupFile.choose("", from: all) == nil && SetupFile.choose("p", from: all) == nil)
    // No name: the newest file, never this app's own, nor an image that is only open.
    #expect(SetupFile.choose(nil, from: all) == parrot && SetupFile.choose(nil, from: [own, open]) == nil)
    // A file before an open image of the same app, though older.
    #expect(SetupFile.choose("duolingo", from: [open, file("Duolingo-4.8.dmg", 1)])?.kind == .image)
}

@Test func versionsInstallersAndTheDownloadMark() {
    #expect(SetupFile.newer("4.10.2", than: "4.8.2") && !SetupFile.newer("4.8.2", than: "4.10.2") && !SetupFile.newer("1.0", than: "1.0"))
    for name in ["Install Spotify", "Adobe Installer", "Uninstall X", "Zoom Setup"] { #expect(SetupFile.isInstaller(name), "\(name)") }
    for name in ["ParrotReady", "Setapp", "Installous Notes"] { #expect(!SetupFile.isInstaller(name), "\(name)") }
    #expect(SetupFile.moved(quarantine: "0083;676a1b2c;Safari;AB;CD") == "0183;676a1b2c;Safari;AB;CD" && SetupFile.moved(quarantine: "0183;1;S;") == "0183;1;S;")
    #expect(SetupFile.moved(quarantine: "zz;1") == nil && SetupFile.moved(quarantine: "") == nil)
}

@Test func appsKeptInTheDock() throws {
    let safari = URL(fileURLWithPath: "/Applications/Safari.app", isDirectory: true), word = URL(fileURLWithPath: "/Applications/Microsoft Word.app", isDirectory: true)
    let one = DockTiles.adding(safari, label: "Safari", id: "com.apple.Safari", to: [])
    let two = DockTiles.adding(word, label: "Microsoft Word", id: nil, to: one)
    #expect(two.count == 2 && DockTiles.has(word, in: two) && !DockTiles.has(word, in: one) && DockTiles.label(two[1]) == "Microsoft Word")
    #expect(DockTiles.has(URL(fileURLWithPath: "/Applications/Safari.app", isDirectory: false), in: one))  // with and without the last slash
    let left = try #require(DockTiles.removing("word", from: two))
    #expect(left.map(DockTiles.label) == ["Safari"] && DockTiles.removing("Maps", from: two) == nil)
    #expect(DockTiles.label(["tile-data": ["file-data": ["_CFURLString": "file:///Applications/VLC%20Two.app/"]]]) == "VLC Two" && DockTiles.label([:]) == "")
    #expect(PropertyListSerialization.propertyList(two, isValidFor: .binary))
}

@Test func namesOfTheAppCommands() {
    func parse(_ s: String) -> SystemAction? { SystemAction.parse("system " + s) ?? nil }
    #expect(parse("install") == .install(nil) && parse("install Parrot Ready") == .install("Parrot Ready"))
    #expect(parse("dock add Safari") == .dockAdd(app: "Safari") && parse("dock remove Microsoft Word") == .dockRemove(app: "Microsoft Word"))
    #expect(parse("eject all") == .eject(nil) && parse("eject Parrot Ready") == .eject("Parrot Ready") && parse("eject") == nil)
    #expect(parse("quit all") == .quitAll && parse("quit Allegro") == .quit(app: "Allegro") && parse("dock settings") != nil && parse("dock") == nil)
}

@Test func openDiskImages() throws {
    func image(_ mounts: [String], _ writable: Bool?) -> [String: Any] {
        var d: [String: Any] = ["image-path": "/x.dmg", "system-entities": [["dev-entry": "/dev/disk4"]] + mounts.map { ["dev-entry": "/dev/disk4s1", "mount-point": $0] }]
        if let writable { d["writeable"] = writable }
        return d
    }
    let info: [String: Any] = ["images": [image(["/Volumes/ParrotReady 1.6"], false), image(["/Volumes/Mine"], true), image([], false),
                                          image(["/Library/Developer/CoreSimulator/Volumes/iOS"], false), image(["/Volumes/Odd"], nil)]]
    let data = try PropertyListSerialization.data(fromPropertyList: info, format: .xml, options: 0)
    // An image that does not say so counts as writable: it may hold the user's own files.
    #expect(OpenImage.list(data) == [OpenImage(mount: "/Volumes/ParrotReady 1.6", writable: false), OpenImage(mount: "/Volumes/Mine", writable: true), OpenImage(mount: "/Volumes/Odd", writable: true)])
    #expect(OpenImage.list(Data()).isEmpty)
}
